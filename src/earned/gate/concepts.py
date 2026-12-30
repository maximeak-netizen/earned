"""What does a piece of Python require its author to know?

Each detector answers that question from the syntax tree, never from the
wording of a request. A prompt can argue with a model; it cannot argue with
``ast``.
"""

from __future__ import annotations

import ast
import builtins
import keyword
import re
import textwrap
import warnings
from dataclasses import dataclass

CONCEPT_NAMES: dict[str, str] = {
    "conditionals": "Conditionals",
    "loops": "Loops",
    "functions": "Functions",
    "recursion": "Recursion",
    "dictionaries": "Dictionaries",
    "comprehensions": "Comprehensions",
    "exceptions": "Exceptions",
    "classes": "Classes",
}

# "dynamic" is not a skill anyone can earn. It marks constructs that can smuggle
# other code past static analysis, so they stay sealed while anything is locked.
DYNAMIC = "dynamic"

_LOOP_BUILTINS = {"sum", "map", "filter", "any", "all", "sorted", "reduce"}
_LOOP_IF_ONE_ARG = {"min", "max"}
_LOOP_CALLS = {"math.prod", "math.fsum", "functools.reduce"}
_DICT_METHODS = {"items", "keys", "values", "setdefault", "get", "fromkeys"}
_DYNAMIC_CALLS = {
    "exec", "eval", "compile", "__import__", "globals", "locals", "vars",
    "getattr", "setattr", "delattr", "breakpoint",
}
_DYNAMIC_MODULES = {
    "importlib", "builtins", "marshal", "pickle", "code", "codeop", "runpy",
    "ctypes", "base64", "codecs", "binascii", "zlib", "types", "__main__",
}
_NOT_DICTS = ("os.environ.", "requests.", "httpx.", "session.")
_DECODERS = {"decode", "translate", "maketrans", "fromhex", "b64decode"}
_SAFE_DUNDERS = {
    "__name__", "__init__", "__str__", "__repr__", "__len__", "__eq__",
    "__lt__", "__le__", "__gt__", "__ge__", "__add__", "__iter__", "__next__",
    "__main__", "__doc__", "__call__", "__getitem__",
}
_BUILTIN_NAMES = frozenset(dir(builtins)) | frozenset(keyword.kwlist)
_HEADERS = ("def", "class", "for", "while", "if", "elif", "else", "try", "except", "finally", "with", "async")


@dataclass(frozen=True)
class Hit:
    """One place where the code exercises a concept."""

    concept: str
    line: int
    why: str
    keys: frozenset[str] = frozenset()  # every statement it covers, for "the student wrote this"


@dataclass
class Parsed:
    trees: list[ast.Module]
    unparsed: list[str]  # lines that could not be analysed
    source: str
    partial: bool  # True when the fragment had to be repaired to be read


def normalise_source(code: str) -> str:
    code = code.replace("\r\n", "\n").replace("\r", "\n").expandtabs(4)
    lines = code.split("\n")
    if any(line.lstrip().startswith(">>>") for line in lines):
        kept = []
        for line in lines:
            stripped = line.lstrip()
            if stripped.startswith((">>> ", "... ")):
                kept.append(stripped[4:])
            else:
                kept.append("")  # printed output
        lines = kept
    return textwrap.dedent("\n".join(lines)).rstrip("\n")


def _try_parse(code: str) -> ast.Module | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return ast.parse(code)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


_HEAD = re.compile(r"\s*([A-Za-z_]+)")


def _head(line: str) -> str:
    match = _HEAD.match(line)
    return match.group(1) if match else ""


def _give_bodies(lines: list[str]) -> None:
    """Turn ``header:`` lines that have no body into ``header: pass``, keeping line numbers."""
    following: int | None = None  # indent of the next line with code, read backwards
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        stripped = line.lstrip()
        if _head(line) in _HEADERS:
            bare = line.split("#")[0].rstrip()
            if bare.endswith(":") and (following is None or following <= _indent(line)):
                lines[index] = bare + " pass"
        if stripped and not stripped.startswith("#"):
            following = _indent(line)


# each repair re-reads the whole fragment, so very broken text is read line by line
MAX_REPAIRS = 200


def repair_parse(source: str) -> tuple[ast.Module | None, list[tuple[int, str]]]:
    """Parse as much as possible without moving any line.

    Lines that cannot be read are blanked one at a time until the rest parses,
    so one stray line of output or a missing colon never hides the structure
    around it. Returns the tree and the ``(index, text)`` of what was dropped.
    """
    lines = source.expandtabs(4).replace("\x00", "").split("\n")
    dropped: list[tuple[int, str]] = []
    coloned: set[int] = set()
    _give_bodies(lines)
    for _ in range(min(len(lines) * 3 + 20, MAX_REPAIRS)):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                return ast.parse("\n".join(lines)), dropped
            except (ValueError, RecursionError, MemoryError):
                return None, dropped
            except SyntaxError as error:
                index = min(max((error.lineno or 1) - 1, 0), len(lines) - 1)
                message = error.msg or ""
        line = lines[index]
        previous = next((i for i in range(index - 1, -1, -1) if lines[i].strip()), None)
        if "expected an indented block" in message and previous is not None:
            header = lines[previous].split("#")[0].rstrip()
            if header.endswith(":"):
                lines[previous] = header + " pass"
                continue
        if "unexpected indent" in message:
            level = _indent(lines[previous]) if previous is not None else 0
            lines[index] = " " * level + line.lstrip()
            continue
        if "unindent does not match" in message:
            levels = [_indent(l) for l in lines[:index] if l.strip() and _indent(l) <= _indent(line)]
            lines[index] = " " * (levels[-1] if levels else 0) + line.lstrip()
            continue
        head, pad = _head(line), " " * _indent(line)
        text = line.strip()
        if head in {"elif", "else", "except", "finally", "case"}:
            rest = text[len(head) :].strip().rstrip(":").split(" as ")[0].strip()
            replacement = pad + (f"if {rest}:" if rest and not rest.startswith(("pass", ":")) else "if 1:")
            if replacement != line and _try_parse(replacement.strip() + " pass") is not None:
                lines[index] = replacement
                _give_bodies(lines)
                continue
        if head in _HEADERS and not text.endswith(":") and index not in coloned:
            coloned.add(index)
            if _try_parse(text + ": pass") is not None:
                lines[index] = line.rstrip() + ":"
                _give_bodies(lines)
                continue
        if not text:  # the error points past the line that caused it
            index = previous if previous is not None else index
            if not lines[index].strip():
                return None, dropped
        dropped.append((index, lines[index].strip()))
        lines[index] = ""
        _give_bodies(lines)
    return None, dropped


def parse_line(stripped: str) -> ast.Module | None:
    """One line on its own, giving block headers a body or a partner."""
    candidates = [stripped]
    bare = stripped.split("#")[0].rstrip()
    if bare.endswith(":"):
        candidates.append(bare + " pass")
    head = _head(stripped)
    body = bare + (" pass" if bare.endswith(":") else "")
    if head in {"elif", "else"}:
        candidates.append("if 0:\n    pass\n" + body)
    if head in {"except", "finally"}:
        candidates.append("try:\n    pass\n" + body)
    for candidate in candidates:
        tree = _try_parse(candidate)
        if tree is not None:
            return tree
    return None


def parse_fragment(code: str) -> Parsed:
    """Read as much of a fragment as possible and report what stayed opaque."""
    source = normalise_source(code)
    tree = _try_parse(source)
    if tree is not None:
        return Parsed([tree], [], source, partial=False)
    tree, dropped = repair_parse(source)
    if tree is not None:
        return Parsed([tree], [text for _, text in dropped], source, partial=True)
    trees, unparsed = [], []
    for line in source.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        single = parse_line(stripped)
        if single is not None:
            trees.append(single)
        else:
            unparsed.append(stripped)
    return Parsed(trees, unparsed, source, partial=True)


def statement_key(node: ast.AST) -> str:
    """Identity of a statement. Compound statements are identified by header."""
    if isinstance(node, (ast.For, ast.AsyncFor)):
        return "for|" + ast.dump(node.target) + ast.dump(node.iter)
    if isinstance(node, ast.While):
        return "while|" + ast.dump(node.test)
    if isinstance(node, ast.If):
        return "if|" + ast.dump(node.test)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return "def|" + node.name + ast.dump(node.args)
    if isinstance(node, ast.ClassDef):
        return "class|" + node.name
    if isinstance(node, ast.Try):
        return "try|" + "".join(ast.dump(h.type) for h in node.handlers if h.type)
    if isinstance(node, ast.With):
        return "with|" + "".join(ast.dump(i) for i in node.items)
    return ast.dump(node)


PASS_KEY = ast.dump(ast.Pass())


def _subtree_keys(node: ast.AST) -> frozenset[str]:
    return frozenset(statement_key(n) for n in ast.walk(node) if isinstance(n, ast.stmt))


def statement_keys(code: str) -> set[str]:
    return {key for tree in parse_fragment(code).trees for key in _subtree_keys(tree)}


def call_keys(code: str) -> set[str]:
    """Identity of every call expression, so a student's own line can be quoted back."""
    return {ast.dump(n) for t in parse_fragment(code).trees for n in ast.walk(t) if isinstance(n, ast.Call)}


def defined_names(code: str) -> set[str]:
    return {
        node.name
        for tree in parse_fragment(code).trees
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _dotted(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def import_aliases(tree: ast.AST) -> dict[str, str]:
    """Local name -> where it really comes from."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                out[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                out[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return out


def resolve(func: ast.AST, aliases: dict[str, str]) -> str:
    dotted = _dotted(func)
    head, _, rest = dotted.partition(".")
    head = aliases.get(head, head)
    return f"{head}.{rest}" if rest else head


class _Visitor(ast.NodeVisitor):
    def __init__(self, tree: ast.Module) -> None:
        self.hits: list[Hit] = []
        self.stack: list[ast.stmt] = []
        self.aliases = import_aliases(tree)
        self.assigned = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}

    def add(self, concept: str, node: ast.AST, why: str) -> None:
        stmt = self.stack[-1] if self.stack else node
        self.hits.append(Hit(concept, getattr(node, "lineno", 1), why, _subtree_keys(stmt)))

    def visit(self, node: ast.AST):
        is_stmt = isinstance(node, ast.stmt)
        if is_stmt:
            self.stack.append(node)
        try:
            self._detect(node)
            self.generic_visit(node)
        finally:
            if is_stmt:
                self.stack.pop()

    def _detect(self, node: ast.AST) -> None:
        if isinstance(node, ast.If):
            self.add("conditionals", node, "if statement")
        elif isinstance(node, ast.IfExp):
            self.add("conditionals", node, "conditional expression")
        elif isinstance(node, ast.Match):
            self.add("conditionals", node, "match statement")
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self.add("loops", node, "for loop")
        elif isinstance(node, ast.While):
            self.add("loops", node, "while loop")
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            self.add("loops", node, "comprehension")
            self.add("comprehensions", node, "comprehension")
            if any(gen.ifs for gen in node.generators):
                self.add("conditionals", node, "comprehension filter")
            if isinstance(node, ast.DictComp):
                self.add("dictionaries", node, "dictionary comprehension")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.add("functions", node, "function definition")
        elif isinstance(node, ast.Lambda):
            self.add("functions", node, "lambda")
        elif isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)):
            self.add("functions", node, type(node).__name__.lower())
        elif isinstance(node, ast.ClassDef):
            self.add("classes", node, "class definition")
        elif isinstance(node, (ast.Try, ast.Raise, ast.TryStar)):
            self.add("exceptions", node, "exception handling")
        elif isinstance(node, ast.Dict):
            self.add("dictionaries", node, "dictionary")
        elif isinstance(node, ast.Call):
            self._call(node)
        elif isinstance(node, ast.Starred):
            if isinstance(node.value, ast.Call) and _dotted(node.value.func) == "range":
                self.add("loops", node, "unpacking range() does the looping")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            self._import(node)
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr not in _SAFE_DUNDERS:
                self.add(DYNAMIC, node, f"reaches into {node.attr}")
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id == "__builtins__":
                self.add(DYNAMIC, node, "reaches into __builtins__")
            elif node.id in _DYNAMIC_CALLS and node.id not in self.assigned:
                self.add(DYNAMIC, node, f"uses {node.id}")
            elif node.id in _LOOP_BUILTINS and node.id not in self.assigned:
                self.add("loops", node, f"{node.id}() does the looping")

    def _call(self, node: ast.Call) -> None:
        target = resolve(node.func, self.aliases)
        name = target.rsplit(".", 1)[-1] if target else getattr(node.func, "attr", "")
        if target in _LOOP_CALLS or target.startswith("itertools."):
            self.add("loops", node, f"{target}() does the looping")
        if isinstance(node.func, ast.Name):
            if name in _LOOP_IF_ONE_ARG and len(node.args) == 1:
                self.add("loops", node, f"{name}() does the looping")
            if name == "iter" and len(node.args) == 2:
                self.add("loops", node, "iter() with a sentinel loops")
            if name in {"bytes", "bytearray"} and node.args and isinstance(
                node.args[0], (ast.List, ast.Tuple, ast.GeneratorExp)
            ):
                self.add(DYNAMIC, node, "builds text out of numbers")
        if name in {"dict", "Counter", "defaultdict"}:
            self.add("dictionaries", node, f"{name}()")
            if name == "Counter":
                self.add("loops", node, "Counter() does the looping")
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in _DICT_METHODS and not target.startswith(_NOT_DICTS):
                self.add("dictionaries", node, f".{node.func.attr}()")
            if node.func.attr in _DECODERS:
                self.add(DYNAMIC, node, "decodes a hidden payload")
            if node.func.attr == "join" and any(
                isinstance(n, ast.Name) and n.id == "chr" for a in node.args for n in ast.walk(a)
            ):
                self.add(DYNAMIC, node, "builds text out of numbers")

    def _import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
            names = {alias.name for alias in node.names}
            if node.module == "functools" and "reduce" in names:
                self.add("loops", node, "functools.reduce does the looping")
            if node.module == "itertools":
                self.add("loops", node, "itertools does the looping")
            if node.module == "math" and {"prod", "fsum"} & names:
                self.add("loops", node, "math.prod does the looping")
            if node.module == "collections" and {"Counter", "defaultdict"} & names:
                self.add("dictionaries", node, "collections helpers")
        else:
            modules = [alias.name for alias in node.names]
        for module in modules:
            if module.split(".")[0] in _DYNAMIC_MODULES:
                self.add(DYNAMIC, node, f"imports {module}")


def _shallow_walk(statement: ast.stmt):
    """Walk a statement's own expressions without entering nested statements."""
    stack: list[ast.AST] = [statement]
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.stmt):
                stack.append(child)


def _through_self(node: ast.AST) -> bool:
    """``self(...)`` or ``self[...]``: a dunder method calling itself."""
    value = node.func if isinstance(node, ast.Call) else node.value if isinstance(node, ast.Subscript) else None
    return isinstance(value, ast.Name) and value.id == "self"


def _self_recursion(tree: ast.Module) -> list[tuple[ast.AST, str]]:
    """Functions that can reach themselves, directly or through each other."""
    graph: dict[str, set[str]] = {}
    nodes: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        func_name, body = None, []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_name = node.name
            body = [*node.body, *node.args.defaults, *(d for d in node.args.kw_defaults if d)]
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                pairs = list(zip(target.elts, value.elts))
            else:
                pairs = [(target, value)]
            for left, right in pairs:
                if not isinstance(left, ast.Name):
                    continue
                if isinstance(right, ast.Lambda):
                    func_name, body = left.id, [right.body]
                elif isinstance(right, (ast.Name, ast.Attribute, ast.List, ast.Tuple, ast.Set, ast.Dict)):
                    # an alias, or a table of functions: calling it is calling those
                    others = {n.id for n in ast.walk(right) if isinstance(n, ast.Name)}
                    others |= {right.attr} if isinstance(right, ast.Attribute) else set()
                    graph.setdefault(left.id, set()).update(others - {left.id})
        if func_name is None:
            continue
        refs: set[str] = set()
        for part in body:
            for inner in ast.walk(part):
                if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Load):
                    refs.add(inner.id)
                elif isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name):
                    if inner.value.id in {"self", "cls"} or inner.attr == func_name:
                        refs.add(inner.attr)
                elif func_name in {"__call__", "__getitem__"} and _through_self(inner):
                    refs.add(func_name)
        graph.setdefault(func_name, set()).update(refs)
        nodes.setdefault(func_name, []).append(node)

    found: list[tuple[ast.AST, str]] = []
    for start, definitions in nodes.items():
        seen: set[str] = set()
        cycle: set[str] = set()
        frontier = list(graph[start])
        while frontier:
            current = frontier.pop()
            if current == start:
                cycle = {start} | seen
                break
            if current in seen or current not in graph:
                continue
            seen.add(current)
            frontier.extend(graph[current])
        if not cycle:
            continue
        # Point at the statement that closes the loop, not the header: a student
        # may own the header while the recursive line is new.
        for definition in definitions:
            if isinstance(definition, ast.Assign):
                found.append((definition, start))
                continue
            before = len(found)
            for inner in ast.walk(definition):
                if inner is definition or not isinstance(inner, ast.stmt):
                    continue
                if any(
                    (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in cycle)
                    or (isinstance(n, ast.Attribute) and n.attr in cycle)
                    or (start in {"__call__", "__getitem__"} and _through_self(n))
                    for n in _shallow_walk(inner)
                ):
                    found.append((inner, start))
            if len(found) == before:  # the loop closes in the header, e.g. a default argument
                found.append((definition, start))
    return found


def _is_reduced(arg: ast.AST, reduced: set[str]) -> bool:
    """``n - 1``, ``xs[1:]``, ``a % b``: the shape of a recursive step."""
    for node in ast.walk(arg):
        if isinstance(node, ast.BinOp):
            sides = (node.left, node.right)
            if all(isinstance(s, ast.Constant) for s in sides):
                continue
            if any(isinstance(s, ast.JoinedStr) or isinstance(getattr(s, "value", None), str) for s in sides):
                continue  # gluing strings together is not a smaller problem
            return True
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            return True
        if isinstance(node, ast.Name) and node.id in reduced:
            return True
    return False


def _inside_functions(tree: ast.Module) -> set[int]:
    return {
        id(child)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for child in ast.walk(node)
        if child is not node
    }


def detect(
    parsed: Parsed,
    strict: frozenset[str] = frozenset(),
    loose: frozenset[str] = frozenset(),
    own_calls: frozenset[str] = frozenset(),
) -> list[Hit]:
    """Every concept the fragment exercises.

    ``strict`` are the names of problems the course sets: a call such as
    ``factorial(n - 1)`` to one of them is a recursive step even when nothing
    else is there to prove it. ``loose`` are other names under discussion; they
    only count inside a ``return`` or an assignment, so that ordinary talk about
    a function is left alone.
    """
    hits: list[Hit] = []
    defined = {
        node.name
        for tree in parsed.trees
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    strict_names = {n.lower() for n in strict}
    loose_names = {n.lower() for n in loose} - strict_names
    for tree in parsed.trees:
        visitor = _Visitor(tree)
        visitor.visit(tree)
        hits.extend(visitor.hits)

        found = _self_recursion(tree)
        # the whole function is the unit: a student may have their own function
        # quoted back, but nobody may finish it for them
        whole: dict[str, set[str]] = {}
        names = {name for _, name in found}
        for function in ast.walk(tree) if names else ():
            if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) and function.name in names:
                whole.setdefault(function.name, set()).update(_subtree_keys(function))
        frozen = {name: frozenset(keys) for name, keys in whole.items()}
        for node, name in found:
            own = frozen.get(name, frozenset())
            keys = own if isinstance(node, ast.stmt) and own else own | _subtree_keys(node)
            hits.append(Hit("recursion", getattr(node, "lineno", 1), f"{name}() calls itself", keys))

        inside = _inside_functions(tree)
        reduced = {
            target.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.BinOp, ast.Subscript))
            and _is_reduced(node.value, set())
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for statement in (n for n in ast.walk(tree) if isinstance(n, ast.stmt)):
            orphan_return = isinstance(statement, ast.Return) and id(statement) not in inside
            codelike = isinstance(statement, (ast.Return, ast.Assign, ast.AugAssign))
            for node in _shallow_walk(statement):
                if not isinstance(node, ast.Call):
                    continue
                if isinstance(node.func, ast.Name):
                    name = node.func.id
                elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    name = node.func.attr
                else:
                    continue
                # Self-application, the classic way to recurse without a name.
                if isinstance(node.func, ast.Name) and any(
                    isinstance(a, ast.Name) and a.id == name for a in node.args
                ):
                    hits.append(Hit("recursion", node.lineno, "self-application", _subtree_keys(statement)))
                    continue
                if name in _BUILTIN_NAMES or ast.dump(node) in own_calls:
                    continue
                if not name.strip("_") and any(_is_reduced(a, reduced) for a in node.args):
                    # ``____(n - 1)``: only the function's own name is missing
                    hits.append(Hit("recursion", node.lineno, "recursive step with a blank name", _subtree_keys(statement)))
                    continue
                if isinstance(node.func, ast.Name) and name in defined and not orphan_return:
                    continue  # the call graph above already judged it
                key = name.lower()
                smaller = any(_is_reduced(a, reduced) for a in node.args)
                varying = any(not isinstance(a, ast.Constant) for a in node.args)
                if (key in strict_names and (smaller or (orphan_return and varying))) or (
                    key in loose_names and codelike and smaller
                ):
                    hits.append(Hit("recursion", node.lineno, f"recursive step {name}(...)", _subtree_keys(statement)))
    return hits
