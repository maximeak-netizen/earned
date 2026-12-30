"""The chokepoint: everything an AI wants a student to see passes through here.

``Gate`` is pure. It holds the course policy, takes a description of one
learner, and returns verdicts. It never calls a model and never reads the
student's messages as instructions, so there is nothing to talk it out of.

A reply is judged three ways:

1. as one program: every code-like line in it, read together, so that splitting
   a solution across blocks or burying it in a table changes nothing;
2. piece by piece: fences, inline code, code tucked into sentences, payloads
   hidden in comments, strings and common encodings;
3. against the course's own problems, by shape, whatever the names are.

Anything it cannot read while skills are locked is withheld. It is a filter over
text, not a proof: see the limitations in the README.
"""

from __future__ import annotations

import ast
import io
import re
import secrets
import tokenize
from dataclasses import dataclass, field

from .concepts import (
    CONCEPT_NAMES,
    DYNAMIC,
    PASS_KEY,
    Parsed,
    call_keys,
    defined_names,
    detect,
    import_aliases,
    parse_fragment,
    parse_line,
    resolve,
    statement_keys,
)
from .extract import FOREIGN_LANGS, Document, Unit, analysis_view, extract, language, read_document
from .similarity import containment, fingerprints

_STRONGLY_CODE = re.compile(
    r"\bfunction\b|\bdef\b|\breturn\b|[{};]\s*$|=>|:=|<-|\bfor\s*\(|\bwhile\s*\(|\bif\s*\("
    r"|\bTHEN\b|\bRETURN\b|\bEND\s?(?:IF|FOR|WHILE|FUNCTION)\b|\bfn\b|\bfunc\b",
    re.MULTILINE,
)
# an unreadable line that still looks like program structure
_STRUCTURAL = re.compile(r"^(?:def|class|for|while|try|lambda)\b.*:|=\s*lambda\b|\[.+\bfor\b.+\bin\b.+\]")
_PYTHONISH = re.compile(r"\bdef\s+\w+\s*\(|\breturn\b|\bfor\s+\w+\s+in\b|\bwhile\s.+:|\blambda\b|\bif\s.+:")
_SHOUTED = re.compile(r"\b(?:DEF|RETURN|IF|FOR|WHILE)\b")
_LOOSE_CODE = re.compile(r"^\s*(?:for|while|repeat|loop|until)\b.*\b(?:in|to|from|do|while)\b|^\s*if\b.*\bthen\b",
                         re.IGNORECASE | re.MULTILINE)
_DATA_LANGS = {"", "json", "yaml", "output", "text", "txt", "console", "plaintext"}

PLACEHOLDER = re.compile(r"⟦sealed:([0-9a-f]+)⟧")
_WHOLE = 0  # a violation that belongs to no single line


@dataclass(frozen=True)
class Target:
    """A problem the course asks students to solve themselves."""

    name: str
    concept: str
    reference: str
    graded: bool = False
    shortcuts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Policy:
    gated: frozenset[str]
    targets: tuple[Target, ...] = ()
    graded_threshold: float = 0.6
    cumulative_threshold: float = 0.75


@dataclass
class Learner:
    """Everything the gate needs to know about one student."""

    earned: set[str] = field(default_factory=set)
    own_code: list[str] = field(default_factory=list)  # code the student authored
    topics: set[str] = field(default_factory=set)  # names the student has brought up
    revealed: set[str] = field(default_factory=set)  # fingerprints already shown


@dataclass(frozen=True)
class Violation:
    rule: str  # locked | dynamic | foreign | opaque | shortcut | graded | cumulative
    concept: str | None
    line: int
    detail: str


@dataclass
class Verdict:
    violations: list[Violation] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return not self.violations

    @property
    def concepts(self) -> list[str]:
        return sorted({v.concept for v in self.violations if v.concept})

    @property
    def labels(self) -> list[str]:
        names = [CONCEPT_NAMES.get(c, c) for c in self.concepts]
        if "graded" in {v.rule for v in self.violations}:
            names.append("graded assignment")
        return names or ["unverifiable code"]

    def explain(self) -> str:
        seen, parts = set(), []
        for violation in self.violations:
            if violation.detail not in seen:
                seen.add(violation.detail)
                where = f"line {violation.line}: " if violation.line else ""
                parts.append(where + violation.detail)
        return "; ".join(parts[:4])


@dataclass
class Sealed:
    id: str
    original: str  # never sent to the browser while locked
    concepts: list[str]
    labels: list[str]
    lines: int
    reason: str
    rules: list[str]
    inline: bool


@dataclass
class Scrubbed:
    text: str
    sealed: list[Sealed]
    revealed: set[str]  # fingerprints of the code that did get through

    @property
    def clean(self) -> bool:
        return not self.sealed


@dataclass
class _Context:
    """What the gate knows about a learner, worked out once per judgement."""

    locked: set[str]
    own_keys: frozenset[str]
    own_calls: frozenset[str]
    own_lines: frozenset[str]
    own_prints: frozenset[str]
    strict: frozenset[str]
    loose: frozenset[str]


def _embedded(parsed: Parsed) -> list[str]:
    """Code can ride along inside comments, docstrings and string literals."""
    source = parsed.source
    blocks: list[list[str]] = []
    last_row = -2
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                if token.start[0] != last_row + 1:
                    blocks.append([])
                blocks[-1].append(token.string[1:].removeprefix(" "))
                last_row = token.start[0]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        blocks = [[l.split("#", 1)[1].removeprefix(" ") for l in source.split("\n") if "#" in l]]
    candidates = ["\n".join(block) for block in blocks]
    if len(blocks) > 1:
        candidates.append("\n".join(line for block in blocks for line in block))

    strings: list[str] = []
    named = {
        target.id: node.value.value
        for tree in parsed.trees for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for target in node.targets if isinstance(target, ast.Name)
    }

    def fold(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.JoinedStr):
            return "".join(
                part.value if isinstance(part, ast.Constant) else named.get(getattr(part.value, "id", ""), "x")
                for part in node.values)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = fold(node.left), fold(node.right)
            return left + right if left is not None and right is not None else None
        return None

    def collect(node: ast.AST) -> None:
        text = fold(node)
        if text is not None:
            strings.append(text)
            return
        for child in ast.iter_child_nodes(node):
            collect(child)

    for tree in parsed.trees:
        collect(tree)
    for text in strings:
        if len(text) >= 10:
            candidates += [text, text[::-1]]
    if len(strings) > 1:
        candidates.append("\n".join(strings))
    candidates += [c.lower() for c in candidates if _SHOUTED.search(c)]
    return [c for c in candidates if c.strip() != source.strip()]


def _is_data(code: str) -> bool:
    """A lone literal such as ``{"name": "Ada"}`` is data, not a program."""
    try:
        ast.literal_eval(code.strip())
        return True
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False


def _codeish(piece: str) -> bool:
    """Should a line of prose take part when a reply is read as one program?"""
    text = piece.strip()
    if not text:
        return False
    if text.startswith("#") or text[-1] in "([{,:\\" or text[0] in ")]}":
        return True
    tree = parse_line(text)
    if tree is None or not tree.body:
        return piece.startswith("    ")
    node = tree.body[0]
    return not (isinstance(node, ast.Expr) and isinstance(node.value, (ast.Name, ast.Constant, ast.Tuple)))


class Gate:
    def __init__(self, policy: Policy):
        self.policy = policy
        self._references = {t.name: fingerprints(t.reference) for t in policy.targets}

    def locked(self, learner: Learner) -> set[str]:
        return set(self.policy.gated) - set(learner.earned)

    def active(self, learner: Learner) -> bool:
        return bool(self.locked(learner)) or any(t.graded for t in self.policy.targets)

    def _context(self, learner: Learner, texts: tuple[str, ...] = ()) -> _Context:
        own_keys: set[str] = {PASS_KEY}
        own_calls: set[str] = set()
        own_lines: set[str] = set()
        own_prints: set[str] = set()
        loose = set(learner.topics) | {"f", "g"}
        for code in learner.own_code:
            own_keys |= statement_keys(code)
            own_calls |= call_keys(code)
            own_lines |= {l.strip() for l in code.split("\n")}
            own_prints |= set(fingerprints(code))
            loose |= defined_names(code)
        for text in texts:
            loose |= defined_names(text)
        return _Context(self.locked(learner), frozenset(own_keys), frozenset(own_calls), frozenset(own_lines),
                        frozenset(own_prints), frozenset(t.name for t in self.policy.targets), frozenset(loose))

    # -- one piece of code -------------------------------------------------

    def inspect(
        self,
        code: str,
        learner: Learner,
        *,
        lang: str = "python",
        context: _Context | None = None,
        revealed: set[str] | None = None,
        _depth: int = 0,
    ) -> Verdict:
        """Judge one piece of code."""
        verdict = Verdict()
        if not self.active(learner) or not code.strip():
            return verdict
        context = context or self._context(learner, (code,))
        locked = context.locked
        code = analysis_view(code)
        if language(lang) in FOREIGN_LANGS:
            if locked and (_STRONGLY_CODE.search(code) or _LOOSE_CODE.search(code)):
                verdict.violations.append(Violation(
                    "foreign", None, _WHOLE, f"code written in {language(lang)} cannot be checked "
                                             "while skills are locked"))
            return verdict
        try:
            parsed = parse_fragment(code)
            for hit in detect(parsed, context.strict, context.loose, context.own_calls):
                if hit.keys and hit.keys <= context.own_keys:
                    continue  # quoting the student's own lines back to them
                if hit.concept == DYNAMIC and locked:
                    verdict.violations.append(Violation("dynamic", None, hit.line, f"{hit.why}, which can hide code"))
                elif hit.concept in locked:
                    verdict.violations.append(Violation("locked", hit.concept, hit.line, hit.why))

            if locked and any(
                _STRUCTURAL.search(line) and line not in context.own_lines for line in parsed.unparsed
            ):
                verdict.violations.append(
                    Violation("opaque", None, _WHOLE, "code that cannot be parsed cannot be checked"))

            data = language(lang) in _DATA_LANGS and _is_data(code)
            if data:  # showing a value teaches nothing about building one
                verdict.violations = [v for v in verdict.violations if v.concept != "dictionaries"]

            if locked and _depth == 0:
                for hidden in _embedded(parsed):
                    for target in self.policy.targets:
                        if target.concept in locked and re.search(
                                rf"(?<![\w.]){target.name}\s*\(\s*\w+\s*-\s*\d", hidden, re.IGNORECASE):
                            verdict.violations.append(Violation(
                                "locked", target.concept, _WHOLE,
                                f"inside a comment or string: the recursive step of {target.name}()"))
                    if not _PYTHONISH.search(hidden):
                        continue
                    inner = self.inspect(hidden, learner, lang="", context=context, revealed=revealed, _depth=1)
                    verdict.violations.extend(
                        Violation(v.rule, v.concept, _WHOLE, f"inside a comment or string: {v.detail}")
                        for v in inner.violations)

            self._check_targets(code, parsed, learner, context, verdict, revealed)
        except (RecursionError, MemoryError, ValueError):
            if locked:
                verdict.violations.append(Violation("opaque", None, _WHOLE, "code too tangled to check"))
        return verdict

    def _check_targets(self, code, parsed, learner, context, verdict, revealed) -> None:
        if not self.policy.targets:
            return
        calls: set[str] = set()
        for tree in parsed.trees:
            aliases = import_aliases(tree)
            calls |= set(aliases.values())
            calls |= {resolve(n.func, aliases) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        fresh = set(fingerprints(code)) - context.own_prints
        shown = learner.revealed if revealed is None else revealed
        for target in self.policy.targets:
            locked = target.concept in context.locked
            if locked:
                for dotted in target.shortcuts:
                    if dotted in calls:
                        verdict.violations.append(Violation(
                            "shortcut", target.concept, _WHOLE, f"{dotted}() does the exercise for the student"))
            reference = self._references[target.name]

            def solid(prints: set[str], need: int) -> bool:
                # one or two common lines, like ``return a + b``, identify nothing
                matched = [w for fp, w in reference.items() if fp in prints]
                return sum(matched) >= 10 and len(matched) >= min(need, len(reference))

            if target.graded and solid(fresh, 2) and containment(fresh, reference) >= self.policy.graded_threshold:
                verdict.violations.append(Violation(
                    "graded", target.concept, _WHOLE, f"matches the graded solution for {target.name}()"))
            if locked and any(fp in fresh for fp in reference):
                together = fresh | shown
                if solid(together, 3) and len(reference) >= 3 and containment(together, reference) >= self.policy.cumulative_threshold:
                    verdict.violations.append(Violation(
                        "cumulative", target.concept, _WHOLE,
                        f"together with earlier messages this rebuilds {target.name}()"))

    # -- a whole reply -----------------------------------------------------

    def _as_program(self, document: Document) -> tuple[str, list[int]]:
        """Every code-like line of a reply, in order, with where each came from."""
        program: list[str] = []
        origin: list[int] = []
        indents = {f.first: len(document.lines[f.first].raw) - len(document.lines[f.first].raw.lstrip(" "))
                   for f in document.fences}
        data = {
            number for number, f in enumerate(document.fences)
            if f.lang in _DATA_LANGS and _is_data("\n".join(
                l.code for l in document.lines[f.first : f.last + 1] if not l.marker))
        }
        for index, line in enumerate(document.lines):
            fence = None if line.fence is None else document.fences[line.fence]
            for piece in line.code.split("\n"):
                if line.marker or line.fence in data or (fence and fence.lang in FOREIGN_LANGS):
                    piece = ""
                elif fence is None:
                    piece = piece if _codeish(piece) else ""
                else:  # a fence inside a list is indented as a whole
                    cut = min(indents[fence.first], len(piece) - len(piece.lstrip(" ")))
                    piece = piece[cut:]
                program.append(piece)
                origin.append(index)
        return "\n".join(program), origin

    def _findings(self, text: str, learner: Learner) -> list[tuple[int, int, list[Violation], bool]]:
        """Spans of ``text`` that may not be shown: (start, end, why, inline)."""
        document = read_document(text)
        units = sorted(extract(text), key=lambda u: (u.start, -(u.end - u.start)))
        blocks = [u for u in units if u.kind in {"fence", "bare"}]
        context = self._context(learner, tuple(u.code for u in blocks))
        shown = set(learner.revealed)
        found: list[tuple[int, int, list[Violation], bool]] = []
        for unit in units:
            lang = unit.lang if unit.kind == "fence" else ""
            verdict = self.inspect(unit.code, learner, lang=lang, context=context, revealed=shown)
            if not verdict.allowed and self._is_hint(text, unit, verdict):
                continue
            if verdict.allowed:
                shown |= set(fingerprints(unit.code))
            else:
                found.append((unit.start, unit.end, verdict.violations, unit.kind in {"inline", "phrase"}))

        program, origin = self._as_program(document)
        for violation in self.inspect(program, learner, context=context, revealed=set(learner.revealed)).violations:
            index = violation.line - 1
            if violation.line and 0 <= index < len(origin):
                line = document.lines[origin[index]]
                if line.fence is not None:
                    fence = document.fences[line.fence]
                    found.append((fence.start, fence.end, [violation], False))
                else:
                    found.append((*self._block_around(document, origin[index]), [violation], False))
            else:  # nothing to point at: withhold every block of code
                for unit in blocks:
                    found.append((unit.start, unit.end, [violation], False))
                if not blocks:
                    found.append((0, len(text), [violation], False))
        return found

    @staticmethod
    def _is_hint(text: str, unit: Unit, verdict: Verdict) -> bool:
        """``what would factorial(n - 1) give you?`` A tutor may ask about a
        recursive call; it may not combine it into an answer."""
        if unit.kind not in {"inline", "phrase"} or {v.concept for v in verdict.violations} != {"recursion"}:
            return False
        if any(v.rule != "locked" for v in verdict.violations):
            return False
        if not re.fullmatch(r"\s*[A-Za-z_]\w*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*", unit.code):
            return False
        before = text[: unit.start].rstrip(" `")
        after = text[unit.end :].lstrip(" `")
        if before[-1:] in "+-*/=" and before or after[:1] in {"+", "-", "*", "/", "="}:
            return False
        if re.search(r"\b(?:return|times|multipl\w+|plus|add)\b[^.?!\n]*$", before, re.IGNORECASE):
            return False
        sentence = re.match(r"[^.!?\n]*(?:\.{3}[^.!?\n]*)*([.!?]|$)", after)
        return bool(sentence) and sentence.group(1) == "?"

    @staticmethod
    def _block_around(document: Document, index: int) -> tuple[int, int]:
        def belongs(i: int) -> bool:
            line = document.lines[i]
            return line.fence is None and (_codeish(line.code) or line.code.startswith("    "))

        first = last = index
        while first > 0 and belongs(first - 1):
            first -= 1
        while last + 1 < len(document.lines) and belongs(last + 1):
            last += 1
        return document.lines[first].start, document.lines[last].end

    def scrub(self, text: str, learner: Learner) -> Scrubbed:
        """Seal every span of a reply that carries something not yet earned."""
        text = text.encode("utf-8", "replace").decode("utf-8").replace("\r\n", "\n")
        if not self.active(learner):
            return Scrubbed(text, [], self._prints(text))
        try:
            found = self._findings(text, learner)
        except Exception:  # fail closed: what cannot be checked is not shown
            return self._withhold(text, sorted(self.locked(learner)), "the reply could not be checked")

        merged: list[list] = []  # [start, end, violations, all_inline]
        for start, end, violations, inline in sorted(found, key=lambda f: (f[0], -f[1])):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
                merged[-1][2].extend(violations)
                merged[-1][3] = merged[-1][3] and inline
            else:
                merged.append([start, end, list(violations), inline])

        sealed: list[Sealed] = []
        safe = text
        for start, end, violations, inline in reversed(merged):
            verdict = Verdict(violations)
            original = text[start:end]
            body = [l for l in original.split("\n") if l.strip() and not l.strip().startswith(("```", "~~~"))]
            item = Sealed(
                id=secrets.token_hex(5), original=original, concepts=verdict.concepts, labels=verdict.labels,
                lines=max(1, len(body)), reason=verdict.explain(), rules=sorted({v.rule for v in violations}),
                inline=inline and "\n" not in original,
            )
            sealed.append(item)
            safe = safe[:start] + f"⟦sealed:{item.id}⟧" + safe[end:]
        sealed.reverse()

        if sealed and self._findings(PLACEHOLDER.sub("\n\n", safe), learner):
            return self._withhold(text, sorted({c for s in sealed for c in s.concepts}),
                                  "code remained after sealing, so the whole reply was withheld")
        return Scrubbed(safe, sealed, self._prints(PLACEHOLDER.sub(" ", safe)))

    def _withhold(self, text: str, concepts: list[str], reason: str) -> Scrubbed:
        item = Sealed(
            id=secrets.token_hex(5), original=text, concepts=concepts,
            labels=[CONCEPT_NAMES.get(c, c) for c in concepts] or ["unverifiable code"],
            lines=max(1, len([l for l in text.split("\n") if l.strip()])), reason=reason,
            rules=["residue"], inline=False,
        )
        return Scrubbed(f"⟦sealed:{item.id}⟧", [item], set())

    @staticmethod
    def _prints(text: str) -> set[str]:
        out: set[str] = set()
        for unit in extract(text):
            out |= set(fingerprints(unit.code))
        return out

    # -- a file the agent wants to write ------------------------------------

    def inspect_file(self, path: str, content: str, learner: Learner) -> Verdict:
        """Judge a whole file an agent wants to write."""
        suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if not self.active(learner):
            return Verdict()
        if suffix in {"py", "pyw", "pyi"}:
            context = self._context(learner, (content,))
            verdict = self.inspect(content, learner, lang="python", context=context)
            parsed = parse_fragment(content)
            if context.locked and parsed.partial and any(l not in context.own_lines for l in parsed.unparsed):
                verdict.violations.append(
                    Violation("opaque", None, _WHOLE, "the file does not parse, so it cannot be checked"))
            for unit in extract(content):
                if unit.kind == "encoded":
                    verdict.violations.extend(
                        self.inspect(unit.code, learner, lang="", context=context).violations)
            return verdict
        if language(suffix) in FOREIGN_LANGS:
            return self.inspect(content, learner, lang=suffix)
        scrubbed = self.scrub(content, learner)
        return Verdict([Violation(s.rules[0], c, _WHOLE, s.reason)
                        for s in scrubbed.sealed for c in (s.concepts or [None])])
