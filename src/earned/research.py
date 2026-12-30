"""For people studying this: random assignment and a pseudonymous export.

``earned serve --study`` puts each student who joins into one of two arms:

``earned``  the harness, as usual
``open``    a plain coding assistant with no gate (the control condition)

Both arms can take the same proofs, so the proofs are an outcome measure that
does not depend on the assistant. Running this on real students needs the usual
ethics approval and consent; the harness does not collect either.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
from pathlib import Path

from .gate import Scrubbed, Verdict
from .store import Store, Student

ARMS = ("earned", "open")


class OpenGate:
    """What the control arm gets: nothing is checked and nothing is withheld."""

    def scrub(self, text: str, learner) -> Scrubbed:
        return Scrubbed(text, [], set())

    def inspect_file(self, name: str, content: str, learner) -> Verdict:
        return Verdict()


def pseudonym(store: Store, student: Student) -> str:
    return hmac.new(store.key, ("export:" + student.id).encode(), hashlib.sha256).hexdigest()[:12]


def summarise(store: Store, student: Student) -> dict:
    events = student.ledger.events()

    def of(kind: str) -> list[dict]:
        return [e["data"] for e in events if e["type"] == kind]

    proofs, answers, saves = of("proof_submitted"), of("defense_answered"), of("file_saved")
    return {
        "student": pseudonym(store, student),
        "arm": student.state.get("arm", "earned"),
        "simulated": student.state["simulated"],
        "joined": round(student.state["created"]),
        "messages": len(of("student_message")),
        "replies": len(of("ai_reply")),
        "sealed": len(of("sealed")),
        "proofs_submitted": len(proofs),
        "proofs_passed": sum(bool(p["passed"]) for p in proofs),
        "questions_right": sum(bool(a["correct"]) for a in answers),
        "questions_wrong": sum(not a["correct"] for a in answers),
        "skills_proven": ";".join(sorted(k for k, v in student.state["earned"].items() if v["how"] == "proof")),
        "files_saved": sum(s["author"] == "you" for s in saves),
        "files_written_by_ai": sum(s["author"] == "ai" for s in saves),
        "pasted_chars": sum(s["pasted_chars"] for s in saves),
        "record_intact": not _broken(store, student),
    }


def _broken(store: Store, student: Student) -> list[str]:
    from .ledger import verify_receipt

    return verify_receipt(student.ledger.receipt(student.name, store.course.id, student.id), store.key)


def export(store: Store, folder: Path, *, include_simulated: bool = False) -> int:
    """Write students.csv and events.jsonl. No names, no text students typed."""
    students = [s for s in store.all() if include_simulated or not s.state["simulated"]]
    folder.mkdir(parents=True, exist_ok=True)
    rows = [summarise(store, s) for s in students]
    if rows:
        with (folder / "students.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    with (folder / "events.jsonl").open("w", encoding="utf-8") as handle:
        for student, row in zip(students, rows):
            for event in student.ledger.events():
                data = {k: v for k, v in event["data"].items() if k not in {"student", "file"}}
                handle.write(json.dumps({"student": row["student"], "arm": row["arm"], "seq": event["seq"],
                                         "ts": event["ts"], "type": event["type"], "data": data}) + "\n")
    return len(rows)
