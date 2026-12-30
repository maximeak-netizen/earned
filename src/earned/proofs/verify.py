"""Turn a submission into evidence: write it, run it, then defend it.

No model is involved anywhere in grading. Every verdict comes from the syntax
tree or from executing the student's own code.
"""

from __future__ import annotations

import ast
import json
import math
import random
from dataclasses import dataclass, field

from ..course import Challenge
from ..gate.concepts import CONCEPT_NAMES, DYNAMIC, detect, parse_fragment
from ..gate.similarity import fingerprints
from .sandbox import run_job, run_tests

_NONE = "__none__"


@dataclass
class Check:
    id: str
    label: str
    passed: bool
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    output: str = ""

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)


@dataclass
class Question:
    kind: str
    prompt: str
    answer: object


def _expected(value):
    return None if value == _NONE else json.loads(json.dumps(value))


# Names a first-year solution never needs, and that can be used to reach into
# the machinery that is grading it.
_OFF_LIMITS = {"eval", "exec", "compile", "globals", "locals", "vars", "getattr", "setattr", "delattr", "open",
               "breakpoint", "memoryview", "tb_frame", "f_back", "f_locals", "f_globals", "gi_frame", "cr_frame",
               "ag_frame"}
_DUNDERS = {"__init__", "__str__", "__repr__", "__len__", "__eq__", "__lt__", "__add__", "__name__", "__main__"}


def _reaching(tree: ast.AST) -> list[str]:
    found = []
    for node in ast.walk(tree):
        name = (node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute)
                else node.name if isinstance(node, ast.FunctionDef) else None)
        if name and (name in _OFF_LIMITS or (name.startswith("__") and name not in _DUNDERS)):
            found.append(f"`{name}` is not available in a proof (line {node.lineno})")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.append(f"proofs are written without imports (line {node.lineno})")
    return found


def _shape(code: str, challenge: Challenge) -> list[Check]:
    concept = CONCEPT_NAMES[challenge.skill]
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return [Check("parses", "Code reads as Python", False, f"line {error.lineno}: {error.msg}")]
    hits = detect(parse_fragment(code))
    tricks = sorted({h.why for h in hits if h.concept == DYNAMIC})

    required = {
        "loops": lambda: any(isinstance(n, (ast.For, ast.While)) for n in ast.walk(tree)),
        "exceptions": lambda: any(isinstance(n, ast.Try) for n in ast.walk(tree)),
    }.get(challenge.skill, lambda: any(h.concept == challenge.skill for h in hits))
    uses = required()

    problems: list[str] = []
    for hit in hits:
        if hit.concept in challenge.forbid:
            problems.append(f"{CONCEPT_NAMES[hit.concept].lower()} are not allowed here (line {hit.line})")
    for node in ast.walk(tree):
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        if name in challenge.forbid_names:
            problems.append(f"`{name}` is not allowed here (line {node.lineno})")
        if isinstance(node, (ast.BinOp, ast.AugAssign)) and type(node.op).__name__ in challenge.forbid_ops:
            problems.append(f"that operator is not allowed here (line {node.lineno})")
    problems.extend(tricks)

    return [
        Check("shape", f"Uses {concept.lower()}", uses,
              "" if uses else f"this solution never exercises {concept.lower()}"),
        Check("shortcuts", "No shortcuts", not problems, "; ".join(dict.fromkeys(problems))),
    ]


def _fuzz_inputs(spec: tuple, rng: random.Random, count: int = 6) -> list[list]:
    def one(rule: dict):
        kind = rule["type"]
        if kind == "int":
            return rng.randint(rule.get("min", 0), rule.get("max", 10))
        if kind == "ints":
            return [rng.randint(rule.get("min", -9), rule.get("max", 9))
                    for _ in range(rng.randint(0, rule.get("max_len", 6)))]
        if kind == "word":
            return "".join(rng.choice("abcde") for _ in range(rng.randint(0, rule.get("max_len", 8))))
        raise ValueError(f"unknown fuzz type {kind}")

    return [[one(rule) for rule in spec] for _ in range(count)] if spec else []


def _tests(code: str, challenge: Challenge, rng: random.Random) -> tuple[Check, str]:
    cases = [[list(args), _expected(out)] for args, out in challenge.tests]
    fixed = len(cases)
    inputs = _fuzz_inputs(challenge.fuzz, rng)
    if inputs:
        truth = run_job({"mode": "eval", "code": challenge.reference, "function": challenge.function,
                         "inputs": inputs})
        if not truth["ok"]:
            raise RuntimeError(f"reference solution for {challenge.id} failed: {truth['error']}")
        cases += [[args, value] for args, value in zip(inputs, truth["values"])]
    reply = run_tests(code, challenge.function, cases)
    if not reply["ok"]:
        return Check("tests", "Passes the tests", False, reply["error"]), reply.get("output", "")
    failures = [(i, r) for i, r in enumerate(reply["results"]) if not r["passed"]]
    if not failures:
        return Check("tests", f"Passes {len(cases)} tests ({len(cases) - fixed} unseen)", True), reply["output"]
    index, first = failures[0]
    call = f"{challenge.function}({', '.join(map(repr, cases[index][0]))})"
    # an unseen test stays unseen: printing its answer would invite a lookup table
    wanted = f", expected {cases[index][1]!r}" if index < fixed else " (a test you have not seen)"
    got = first.get("error") or f"returned {first.get('got')!r}{wanted}"
    return Check("tests", f"Passes the tests ({len(failures)} of {len(cases)} fail)", False,
                 f"{call} {got}"), reply["output"]


def _originality(code: str, revealed: set[str], pasted: int) -> Check:
    mine = fingerprints(code)
    total = sum(mine.values())
    copied = sum(w for fp, w in mine.items() if fp in revealed) / total if total else 0.0
    share = pasted / max(len(code), 1)
    if pasted > 24 and share > 0.2:
        return Check("original", "Your own work", False, "most of this was pasted in; type it yourself")
    if copied > 0.6:
        return Check("original", "Your own work", False,
                     "this is very close to code the assistant showed you; write it your own way")
    return Check("original", "Your own work", True)


def check_submission(code: str, challenge: Challenge, *, revealed: set[str] | None = None,
                     pasted: int = 0, seed: int | None = None) -> Report:
    report = Report()
    shape = _shape(code, challenge)
    if len(shape) == 1:  # did not parse
        report.checks = shape
        return report
    reaching = _reaching(ast.parse(code))
    if reaching:  # never run it: it could tamper with its own grading
        report.checks = [Check("safe", "Only ordinary Python", False, "; ".join(reaching[:3]))]
        return report
    tests, report.output = _tests(code, challenge, random.Random(seed))
    report.checks = [tests, *shape, _originality(code, revealed or set(), pasted)]
    return report


def _literal(value) -> str:
    return repr(value)


def _first_loop_line(code: str) -> int | None:
    loops = [n for n in ast.walk(ast.parse(code)) if isinstance(n, (ast.For, ast.While))]
    if not loops:
        return None
    loop = min(loops, key=lambda n: n.lineno)
    return None if loop.body[0].lineno == loop.lineno else loop.body[0].lineno


def _return_count(code: str, function: str) -> int:
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            return sum(isinstance(n, ast.Return) for n in ast.walk(node))
    return 0


def _ask(code: str, challenge: Challenge, spec: dict) -> Question | None:
    kind, args = spec["kind"], list(spec["args"])
    function = challenge.function
    call = f"{function}({', '.join(map(_literal, args))})"
    probe: dict = {}
    if kind == "iterations":
        line = _first_loop_line(code)
        if line is None:
            return None
        probe = {"body_line": line}
    if kind == "line" and _return_count(code, function) < 2:
        return None
    reply = run_job({"mode": "trace", "code": code, "function": function, "args": args, "probe": probe})
    if not reply["ok"]:
        return None
    stats = reply["stats"]
    if kind == "calls" and stats["calls"] > 1:
        return Question(kind, f"You run `{call}`. How many times is `{function}` called in total, "
                              "counting that first call?", stats["calls"])
    if kind == "iterations" and stats["iterations"] > 0:
        return Question(kind, f"You run `{call}`. How many times does the body of your loop run?",
                        stats["iterations"])
    if kind == "line" and stats["return_line"]:
        return Question(kind, f"You run `{call}`. Which line number of your code holds the "
                              "`return` that answers it?", stats["return_line"])
    if kind == "returns":
        return Question(kind, f"Without running it: what does `{call}` return?", stats["result"])
    return None


def defense_question(code: str, challenge: Challenge, seed: int | None = None) -> Question:
    """A question about execution whose answer only this code can give."""
    rng = random.Random(seed)
    specs = list(challenge.defense)
    rng.shuffle(specs)
    fallback = {"kind": "returns", "args": list(challenge.tests[-1][0])}
    for spec in [*specs, fallback]:
        question = _ask(code, challenge, spec)
        if question is not None:
            return question
    raise RuntimeError(f"could not build a defense question for {challenge.id}")


def answer_matches(given: str, expected) -> bool:
    text = given.strip().strip("`").rstrip(".")
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        value = text
    if expected is None:
        return value is None or str(value).lower() in {"none", "nothing"}
    if isinstance(expected, str):
        return str(value) == expected
    if isinstance(expected, bool):
        return value is expected
    if isinstance(expected, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isclose(value, expected)
    try:
        return json.loads(json.dumps(value)) == expected
    except (TypeError, ValueError):
        return False
