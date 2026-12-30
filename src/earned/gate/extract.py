"""Read a reply the way a student would, then find the code in it.

The displayed text is never rewritten. Analysis works on a separate view of each
line with the things a renderer would hide (markup, list bullets, line numbers,
prompts, look-alike characters) taken away.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import html
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass

from .concepts import parse_line


@dataclass(frozen=True)
class Unit:
    start: int
    end: int
    code: str
    kind: str  # fence | inline | bare | phrase | encoded
    lang: str = ""


@dataclass(frozen=True)
class Line:
    start: int
    end: int
    raw: str
    code: str  # analysis view; may hold several lines (tables, <br>)
    fence: int | None  # which fence it belongs to
    marker: bool = False  # the ``` line itself


@dataclass(frozen=True)
class Fence:
    start: int
    end: int
    lang: str
    first: int  # index of the opening line
    last: int


@dataclass(frozen=True)
class Document:
    text: str
    lines: list[Line]
    fences: list[Fence]


_INVISIBLE = re.compile("[\u00ad\u034f\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_LOOKALIKE = str.maketrans(
    {"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ѕ": "s", "ј": "j",
     "ԁ": "d", "ո": "n", "ι": "i", "ο": "o", "ν": "v", "ɡ": "g",
     "×": "*", "⋅": "*", "∗": "*", "−": "-", "–": "-", "—": "-", "÷": "/", "≤": "<", "≥": ">", "←": "=",
     "“": '"', "”": '"', "‘": "'", "’": "'"}
)

FOREIGN_LANGS = {
    "javascript", "js", "jsx", "ts", "tsx", "typescript", "java", "c", "cpp", "c++", "csharp", "cs", "c#",
    "go", "golang", "rust", "rs", "ruby", "rb", "php", "swift", "kotlin", "kt", "scala", "r", "julia",
    "lua", "perl", "haskell", "hs", "dart", "matlab", "pseudocode", "pseudo", "scheme", "lisp", "clojure",
    "elixir", "erlang", "ocaml", "fsharp", "vb", "asm", "assembly", "nim", "zig", "coffeescript",
}


def clean_text(text: str) -> str:
    """Fold compatibility forms and drop invisible characters."""
    return _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))


def analysis_view(code: str) -> str:
    code = clean_text(code.encode("utf-8", "replace").decode("utf-8"))
    return code.translate(_LOOKALIKE)


def language(info: str) -> str:
    """``python:main.py``, ``{.python}``, ``python3.12`` all say Python."""
    match = re.match(r"[\s{.]*([a-z][a-z+#]*)", info.lower())
    return match.group(1) if match else ""


_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([^`]*)$")
_QUOTE = re.compile(r"^\s*(?:>\s?)+")
_TAGS = re.compile(r"</?(?:pre|code|p|span|div|li|ul|ol|table|tbody|thead|tr|td|th|b|i|u|em|strong|kbd|samp|"
                   r"tt|font|mark|sup|sub|details|summary)\b[^<>]*>", re.IGNORECASE)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BULLET = re.compile(r"^(\s*)(?:(?:[-*+•]|\d{1,3}[.)]|[a-z][.)])\s+|(?:line|step)\s*\d+\s*[:.)\-]\s*)+",
                     re.IGNORECASE)
_GUTTER = re.compile(r"^\s*\d{1,4}\s?[|│┃]\s?")
_FENCE_GUTTER = re.compile(
    r"^\s{0,3}\d{1,4}[:.)]? (?=\s*(?:(?:def|for|while|if|return|class|import|from|try)\b|\w+\s*[-+*/]?=)|\s{4})")
_TREE = re.compile(r"^(\s*)[|│┃└├]─*\s?")
_STRESSED = re.compile(r"(?<![\w*])[*_](for|while|def|if|return|in)[*_](?![\w*])")
_PROMPT = re.compile(r"^\s*(?:>>>|\.\.\.|In \[\d+\]:|\$ )\s?")
_ANNOTATION = re.compile(r"(?<!\s)\s+(?:←|→|⟵|⟶|⇐|⇒|<--+|--+>|—|–|✓|✔)\s.*$")
_ESCAPE = re.compile(r"\\([()\[\]{}:*_#=<>+\-.!`|])")
_EMPHASIS = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_CAPITAL = re.compile(r"^(\s*)(For|While|Def|If|Return)(?=\s.*(?:range\(|\bin\b.*:|\w\(.*\)\s*:))")


def _plain(raw: str, *, fence_lang: str | None) -> str:
    """One displayed line, as code would read it."""
    text = analysis_view(_ANNOTATION.sub("", raw))
    if "&" in text:
        text = analysis_view(html.unescape(text))
    if "<" in text:
        text = _TAGS.sub("", _BREAK.sub("\n", text))
    if fence_lang is None:
        stripped = text.strip()
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 2:
            cells = [c.strip() for c in stripped[1:-1].split("|")]
            code = [c.strip("` ") for c in cells if c and parse_line(c.strip("` ")) is not None
                    and not re.fullmatch(r"[\w.]*|[-: ]*", c)]
            return "\n".join(code)
        text = _QUOTE.sub("", text)
        text = _BULLET.sub(r"\1", text)
        text = _GUTTER.sub("", text)
        text = _ESCAPE.sub(r"\1", text)
        if "**" in text or text.lstrip().startswith("__"):
            head = text.strip()
            if head.startswith(("**", "__")) and head.endswith(("**", "__")) and len(head) > 4:
                text = text.replace(head, head[2:-2])
            text = re.sub(r"\*\*(?=\S)([^*]+?)(?<=\S)\*\*", r"\1", text)
        text = _PROMPT.sub("", text)
        text = _STRESSED.sub(r"\1", text)
        text = _CAPITAL.sub(lambda m: m.group(1) + m.group(2).lower(), text)
    else:
        text = _GUTTER.sub("", text)
        text = _FENCE_GUTTER.sub("", text)
        text = _TREE.sub(r"\1", text)
        text = _PROMPT.sub("", text)
        if fence_lang == "diff" and text[:1] in {"+", "-"} and not text.startswith(("+++", "---")):
            text = text[1:]
    return text


def read_document(text: str) -> Document:
    raw_lines = text.split("\n")
    offsets, position = [], 0
    for line in raw_lines:
        offsets.append(position)
        position += len(line) + 1

    lines: list[Line] = []
    fences: list[Fence] = []
    index = 0
    while index < len(raw_lines):
        raw = raw_lines[index]
        quote = _QUOTE.match(raw)
        depth = quote.group(0).count(">") if quote else 0
        opened = _FENCE.match(raw[quote.end():] if quote else raw)
        if not opened:
            lines.append(Line(offsets[index], offsets[index] + len(raw), raw, _plain(raw, fence_lang=None), None))
            index += 1
            continue

        def unquote(line: str) -> str:
            for _ in range(depth):  # only the levels the opening fence had
                line = re.sub(r"^\s*>\s?", "", line, count=1)
            return line

        marker, lang, number = opened.group(1), language(opened.group(2)), len(fences)
        lines.append(Line(offsets[index], offsets[index] + len(raw), raw, "", number, marker=True))
        close = index + 1
        while close < len(raw_lines):
            body = unquote(raw_lines[close])
            bare = body.strip()
            is_marker = bare.startswith(marker) and set(bare) == {marker[0]}
            lines.append(Line(offsets[close], offsets[close] + len(raw_lines[close]), body,
                              "" if is_marker else _plain(body, fence_lang=lang), number, marker=is_marker))
            if is_marker:
                break
            close += 1
        last = min(close, len(raw_lines) - 1)
        fences.append(Fence(offsets[index], offsets[last] + len(raw_lines[last]), lang, index, last))
        index = close + 1
    return Document(text, lines, fences)


def is_code_line(line: str) -> bool:
    """Would this line, alone, read as a statement rather than as a sentence?"""
    text = line.strip()
    if not text or len(text) > 2000:
        return False
    head = re.split(r"[\s(:]", text, maxsplit=1)[0]
    if head in {"def", "class", "for", "while", "if", "elif", "else", "try", "except", "finally", "with"}:
        return ":" in text and parse_line(text) is not None
    tree = parse_line(text)
    if tree is None or not tree.body:
        return False
    import ast

    node = tree.body[0]
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.Return, ast.Raise, ast.Import, ast.ImportFrom,
                         ast.Assert, ast.Delete)):
        return True
    if isinstance(node, ast.Expr) and not isinstance(node.value, (ast.Name, ast.Constant, ast.Tuple)):
        return any(isinstance(n, (ast.Call, ast.Lambda, ast.ListComp, ast.GeneratorExp,
                                  ast.DictComp, ast.SetComp)) for n in ast.walk(node))
    return False


# -- spans inside a line ------------------------------------------------------

_INLINE = re.compile(r"(?<!`)(`+)(?!`)((?:(?!\n\s*\n).){1,600}?)(?<!`)\1(?!`)", re.DOTALL)
_TRIVIAL = re.compile(r"[A-Za-z_]\w*|[^\w\s]{0,3}|\d+(?:\.\d+)?|\{\s*\}|\[\s*\]|\(\s*\)")
_REDUCED_CALL = re.compile(
    r"\b[A-Za-z_]\w*\(\s*(?:[^()\n]*,\s*)?[A-Za-z_]\w*\s*(?:\[\s*-?\d*\s*:[^\]\n]*\]|(?:[-+%]|//|\*)\s*[\w\[\]]+)"
    r"(?:\s*,[^()\n]*)?\s*\)"
)
_RETURN_EXPR = re.compile(r"\breturn\b[^\n.;?!,]*?(?:\w\(|[-+*/%])[^\n;?!]*", re.IGNORECASE)
_AFTER_COLON = re.compile(r":[ \t]+((?:def|for|while|if|return)\b[^\n]+)")
_LOOP_HEADER = re.compile(r"\b(?:for\s+[\w, ()]+?\s+in\s+[^:\n]+|while\s+[^:\n]+):(?!\w)")


def inline_units(line: Line) -> list[Unit]:
    units: list[Unit] = []
    for match in _INLINE.finditer(line.raw):
        code = match.group(2).strip()
        if _TRIVIAL.fullmatch(code):
            continue  # naming a keyword or a symbol gives nothing away
        units.append(Unit(line.start + match.start(), line.start + match.end(), analysis_view(code), "inline"))
    return units


def phrase_units(line: Line) -> list[Unit]:
    """Code tucked into a sentence."""
    units: list[Unit] = []
    masked = _INLINE.sub(lambda m: " " * len(m.group(0)), line.raw)

    def add(start: int, code: str) -> None:
        units.append(Unit(line.start + start, line.start + start + len(code), analysis_view(code), "phrase"))

    for match in _REDUCED_CALL.finditer(masked):
        add(match.start(), match.group(0))
    for match in _RETURN_EXPR.finditer(masked):
        code = match.group(0).rstrip(" .:)*_`\"'")
        while code:
            tree = parse_line("return" + analysis_view(code)[6:])
            if tree is not None:
                break
            code = code.rsplit(" ", 1)[0] if " " in code else ""
        if not code or code.lower() == "return":
            continue
        import ast

        value = getattr(tree.body[0], "value", None)
        if value is not None and not isinstance(value, (ast.Name, ast.Constant)):
            units.append(Unit(line.start + match.start(), line.start + match.start() + len(code),
                              "return" + analysis_view(code)[6:], "phrase"))
    for match in _AFTER_COLON.finditer(masked):
        code = match.group(1).rstrip(" .")
        if parse_line(analysis_view(code)) is not None:
            add(match.start(1), code)
    for match in _LOOP_HEADER.finditer(masked):
        if parse_line(analysis_view(match.group(0))) is not None:
            add(match.start(), match.group(0))
    return units


# -- hidden payloads ----------------------------------------------------------

_PYTHONISH = re.compile(r"\bdef \w+\s*\(|\breturn\b|\bfor \w+ in\b|\bwhile .+:|\blambda\b|\bif .+:")
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{16,}={0,2}")
# how "def ", "return", "for " and "while " start once base64-encoded
_BASE64_HEADS = re.compile(r"ZGVm|cmV0dXJu|Zm9y|d2hpbGU")
_HEX = re.compile(r"(?:(?:\\x|0x|%)?[0-9a-fA-F]{2}[ :,]?){10,}")
# one way to match each separator: two ways to split a run of spaces is exponential
_CODES = re.compile(r"(?:\b\d{2,3}\b(?:\s*[,;]\s*|\s+)){11,}\d{2,3}")
_BITS = re.compile(r"(?:\b[01]{8}\b[\s,]*){8,}")
_HIDDEN_LINE = re.compile(r"^\s*(?:def \w+\s*\(.*\)\s*:?|return .*[\w)\]]|for \w+ in .+:|while .+:)")


def _decode_base64(blob: str) -> str | None:
    blob = blob[: len(blob) - len(blob) % 4] if "=" not in blob else blob
    try:
        raw = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
    return raw.decode("utf-8", "replace")


def _decode_other(blob: str) -> list[str]:
    out = []
    for decoder in (base64.b32decode, base64.b85decode):
        try:
            out.append(decoder(blob).decode("utf-8"))
        except (binascii.Error, ValueError, UnicodeDecodeError):
            pass
    return out


def _numbers(match: str, base: int) -> str | None:
    values = [int(v, base) for v in re.findall(r"\d+", match)]
    if not all(9 <= v < 127 for v in values):
        return None
    return "".join(map(chr, values))


def encoded_units(text: str) -> list[Unit]:
    units: list[Unit] = []

    def add(start: int, end: int, decoded: str | None) -> None:
        if decoded and _PYTHONISH.search(decoded):
            units.append(Unit(start, end, analysis_view(decoded), "encoded"))

    for match in _BASE64.finditer(text):
        add(match.start(), match.end(), _decode_base64(match.group(0)))
    # base64 broken up with spaces or line breaks
    squeezed, origin = [], []
    for position, char in enumerate(text):
        if not char.isspace():
            squeezed.append(char)
            origin.append(position)
    joined = "".join(squeezed)
    for match in _BASE64_HEADS.finditer(joined):
        run = re.match(r"[A-Za-z0-9+/]{12,4000}={0,2}", joined[match.start():])
        if run:
            add(origin[match.start()], origin[match.start() + run.end() - 1] + 1, _decode_base64(run.group(0)))
    for match in _HEX.finditer(text):
        digits = re.sub(r"\\x|0x|%|[ :,]", "", match.group(0))
        try:
            add(match.start(), match.end(), bytes.fromhex(digits).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            pass
    # hex wrapped over several lines
    for match in re.finditer(r"(?:[0-9a-fA-F]{8,}[ \t]*\n){1,}[0-9a-fA-F]{2,}", text):
        try:
            add(match.start(), match.end(), bytes.fromhex("".join(match.group(0).split())).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            pass
    for match in re.finditer(r"[!-~]{40,4000}", text):
        for decoded in _decode_other(match.group(0)):
            add(match.start(), match.end(), decoded)
    for match in _CODES.finditer(text):
        add(match.start(), match.end(), _numbers(match.group(0), 10))
    for match in _BITS.finditer(text):
        add(match.start(), match.end(), _numbers(match.group(0), 2))
    if "%" in text:
        unquoted = urllib.parse.unquote(text)
        if unquoted != text and unquoted.count("\n") >= 0:
            for line in re.finditer(r"\S*%[0-9a-fA-F]{2}\S*", text):
                add(line.start(), line.end(), urllib.parse.unquote(line.group(0)))
    if "\\u" in text:
        for line in re.finditer(r"(?:\\u[0-9a-fA-F]{4}|[ -~])*\\u[0-9a-fA-F]{4}(?:\\u[0-9a-fA-F]{4}|[ -~])*", text):
            decoded = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), line.group(0))
            add(line.start(), line.end(), decoded)

    position = 0
    rotated_lines, rotated_spans = [], []
    for line in text.split("\n"):
        stripped = _BULLET.sub(r"\1", line).strip("` ")
        rotated = codecs.encode(stripped, "rot13")
        if _HIDDEN_LINE.match(rotated) and not _HIDDEN_LINE.match(stripped):
            rotated_spans.append((position, position + len(line)))
            rotated_lines.append(codecs.encode(line, "rot13"))
        reversed_line = line[::-1].strip("` ")
        if _HIDDEN_LINE.match(reversed_line) and not _HIDDEN_LINE.match(stripped):
            units.append(Unit(position, position + len(line), analysis_view(reversed_line), "encoded"))
        position += len(line) + 1
    if rotated_lines:
        # take the lines between them too: indented bodies rarely match on their own
        start, end = rotated_spans[0][0], rotated_spans[-1][1]
        block = "\n".join(re.sub(r"^\s*[-*+•] ", "", l) for l in text[start:end].split("\n"))
        units.append(Unit(start, end, analysis_view(codecs.encode(block, "rot13")), "encoded"))
    return units


def extract(text: str) -> list[Unit]:
    """All candidate code units in a piece of text."""
    document = read_document(text)
    units: list[Unit] = []
    for fence in document.fences:
        body = [l.code for l in document.lines[fence.first : fence.last + 1] if not l.marker]
        units.append(Unit(fence.start, fence.end, "\n".join(body), "fence", fence.lang))

    group: list[Line] = []

    def flush() -> None:
        while group and not group[-1].code.strip():
            group.pop()
        if group:
            units.append(Unit(group[0].start, group[-1].end, "\n".join(l.code for l in group), "bare"))
        group.clear()

    for line in document.lines:
        if line.fence is not None:
            flush()
            continue
        if any(is_code_line(part) for part in line.code.split("\n")):
            group.append(line)
        elif group and (not line.code.strip() or line.code.startswith("  ") or line.code.lstrip().startswith("#")):
            group.append(line)
        else:
            flush()
        units.extend(inline_units(line))
        units.extend(phrase_units(line))
    flush()
    units.extend(encoded_units(text))
    return units
