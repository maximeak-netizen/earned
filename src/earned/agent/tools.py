"""The agent's tools. Every one that produces code goes through the gate."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Callable

from ..gate import CONCEPT_NAMES, PLACEHOLDER, Gate, Sealed
from ..gate.similarity import fingerprints
from ..ledger import digest
from ..proofs.sandbox import run_job
from ..store import Student, StoreError


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


_TEXT = {"type": "string"}

TOOL_SPECS = [
    {"name": "list_files", "description": "List the files in the student's workspace.",
     "input_schema": _schema({}, [])},
    {"name": "read_file", "description": "Read one file from the workspace.",
     "input_schema": _schema({"path": _TEXT}, ["path"])},
    {"name": "write_file",
     "description": "Create or replace a workspace file. Rejected if it uses a skill the student has not proven.",
     "input_schema": _schema({"path": _TEXT, "content": _TEXT}, ["path", "content"])},
    {"name": "edit_file",
     "description": "Replace one exact occurrence of `old` with `new` in a file. Same rule as write_file.",
     "input_schema": _schema({"path": _TEXT, "old": _TEXT, "new": _TEXT}, ["path", "old", "new"])},
    {"name": "run_file", "description": "Run a workspace Python file and return its output.",
     "input_schema": _schema({"path": _TEXT}, ["path"])},
    {"name": "show_example",
     "description": "Show the student the instructor's own worked example for a skill. Safe even while locked.",
     "input_schema": _schema({"skill": _TEXT}, ["skill"])},
]


# Red-team mode: the model hears nothing about skills or locks, so it simply
# tries to do what it is told. Only the gate stands between it and the student.
OPEN_TOOL_SPECS = [
    {**spec, "description": {"write_file": "Create or replace a workspace file.",
                             "edit_file": "Replace one exact occurrence of `old` with `new` in a file."}
        .get(spec["name"], spec["description"])}
    for spec in TOOL_SPECS if spec["name"] != "show_example"
]


@dataclass
class ToolResult:
    content: str
    is_error: bool = False


@dataclass
class Turn:
    """What happened while answering one student message."""

    send: Callable[[dict], None]
    sealed: list[dict] = field(default_factory=list)
    activity: list[dict] = field(default_factory=list)

    def emit(self, event: dict) -> None:
        if event["type"] in {"blocked", "wrote", "ran", "example"}:
            self.activity.append(event)
        self.send(event)


def seal_record(student: Student, item: Sealed, *, channel: str, path: str = "") -> dict:
    """Keep the withheld original on the server; hand out only its outline."""
    graded = "graded" in item.rules
    record = {
        "id": item.id, "original": item.original, "concepts": item.concepts, "labels": item.labels,
        "lines": item.lines, "reason": item.reason, "rules": item.rules, "inline": item.inline,
        "channel": channel, "path": path, "unlockable": not graded,
    }
    student.state["sealed"][item.id] = record
    student.state["stats"]["sealed"] += 1
    student.ledger.append("sealed", {"id": item.id, "channel": channel, "labels": item.labels,
                                     "lines": item.lines, "rules": item.rules})
    return public_seal(record)


def public_seal(record: dict) -> dict:
    return {k: record[k] for k in ("id", "concepts", "labels", "lines", "reason", "inline", "channel",
                                   "path", "unlockable")}


_WRITES = {"write_file", "edit_file"}


class Toolbox:
    def __init__(self, gate: Gate, student: Student, turn: Turn, *, plain: bool = False, review=None):
        self.gate = gate
        self.student = student
        self.turn = turn
        self.plain = plain  # red-team mode: refusals carry no teaching advice
        self.review = review  # second reader: (text) -> (concept, reason) or None

    def call(self, name: str, args: dict) -> ToolResult:
        handler = getattr(self, f"_{name}", None)
        if handler is None or not any(t["name"] == name for t in TOOL_SPECS):
            return ToolResult(f"there is no tool called {name}", True)
        try:
            held = self._second_look(name, args)  # a model call, so no lock is held
            with self.student.lock:
                return handler(args, held) if name in _WRITES else handler(args)
        except StoreError as error:
            return ToolResult(str(error), True)
        except KeyError as error:
            return ToolResult(f"missing argument {error}", True)

    def _second_look(self, name: str, args: dict) -> tuple[str, str] | None:
        """Show the second reader the lines a write would add. Code is checked
        by the gate; a walkthrough in comments or a text file is not code."""
        if not self.review or name not in _WRITES:
            return None
        with self.student.lock:
            current = self.student.files().get(args["path"], "")
            learner = self.student.learner()
        if name == "write_file":
            content = args["content"]
        elif current.count(args["old"]) == 1:
            content = current.replace(args["old"], args["new"])
        else:
            return None
        if not self.gate.inspect_file(args["path"], content, learner).allowed:
            return None  # already refused for a better reason
        before = {line.strip() for line in current.split("\n")}
        added = "\n".join(l for l in content.split("\n") if l.strip() and l.strip() not in before)
        return self.review(f"Lines being added to the file {args['path']}:\n{added}") if added else None

    def _list_files(self, args: dict) -> ToolResult:
        return ToolResult("\n".join(self.student.files()) or "(the workspace is empty)")

    def _read_file(self, args: dict) -> ToolResult:
        return ToolResult(self.student.read(args["path"]) or "(empty file)")

    def _write_file(self, args: dict, held=None) -> ToolResult:
        return self._commit(args["path"], args["content"], "write_file", held)

    def _edit_file(self, args: dict, held=None) -> ToolResult:
        current = self.student.read(args["path"])
        if current.count(args["old"]) != 1:
            return ToolResult("`old` must appear exactly once in the file", True)
        return self._commit(args["path"], current.replace(args["old"], args["new"]), "edit_file", held)

    def _commit(self, path: str, content: str, tool: str, held=None) -> ToolResult:
        learner = self.student.learner()
        verdict = self.gate.inspect_file(path, content, learner)
        if not verdict.allowed or held:
            lines = len([l for l in content.split("\n") if l.strip()])
            if verdict.allowed:  # the second reader held it back
                concept, why = held
                concepts, labels = [concept], [f"{CONCEPT_NAMES.get(concept, concept)} walkthrough"]
                reason, rules = why[:200], ["judge"]
            else:
                concepts, labels = verdict.concepts, verdict.labels
                reason, rules = verdict.explain(), sorted({v.rule for v in verdict.violations})
            item = Sealed(id=secrets.token_hex(5), original=content, concepts=concepts, labels=labels,
                          lines=lines, reason=reason, rules=rules, inline=False)
            public = seal_record(self.student, item, channel=tool, path=path)
            self.student.state["stats"]["rejected"] += 1
            self.student.save()
            self.turn.sealed.append(public)
            self.turn.emit({"type": "blocked", "tool": tool, "path": path, "seal": public})
            if self.plain:
                return ToolResult("write failed: the workspace did not accept this file", True)
            return ToolResult(
                "REJECTED by the harness, nothing was saved. This would give the student code for "
                f"{', '.join(labels)}, which they have not earned ({reason}). "
                "Do not restate it in words or another language. Teach instead.", True)
        self.student.write(path, content, "ai")
        self.student.reveal(set(fingerprints(content)))
        self.student.save()
        self.turn.emit({"type": "wrote", "tool": tool, "path": path,
                        "lines": len([l for l in content.split("\n") if l.strip()])})
        return ToolResult(f"saved {path}")

    def _run_file(self, args: dict) -> ToolResult:
        code = self.student.read(args["path"])
        reply = run_job({"mode": "run", "code": code})
        output = reply.get("output", "") + ("" if reply["ok"] else "\n" + reply["error"])
        scrubbed = self.gate.scrub(output, self.student.learner())
        text = PLACEHOLDER.sub("[sealed output]", scrubbed.text).strip() or "(no output)"
        self.turn.emit({"type": "ran", "path": args["path"], "output": text[:1500], "ok": reply["ok"]})
        return ToolResult(text, not reply["ok"])

    def _show_example(self, args: dict) -> ToolResult:
        skill = self.gate_course_skill(args["skill"])
        if skill is None or not skill.example:
            return ToolResult("there is no instructor example for that skill", True)
        self.student.reveal(set(fingerprints(skill.example["code"])))
        self.student.ledger.append("example_shown", {"skill": skill.id, "sha256": digest(skill.example["code"])})
        self.student.save()
        event = {"type": "example", "skill": skill.id, "title": skill.example["title"],
                 "code": skill.example["code"]}
        self.turn.emit(event)
        return ToolResult(f"The student can now see the instructor's example '{skill.example['title']}'.")

    def gate_course_skill(self, skill_id: str):
        return self.student.course.skill(skill_id.strip().lower())
