"""The agent loop: model proposes, harness disposes."""

from __future__ import annotations

import secrets
import threading
from typing import Callable

from ..gate import CONCEPT_NAMES, PLACEHOLDER, Gate, Sealed
from ..ledger import digest
from ..research import OpenGate
from ..store import Store, Student
from .providers.base import ProviderError
from .tools import OPEN_TOOL_SPECS, TOOL_SPECS, Toolbox, Turn, public_seal, seal_record

MAX_STEPS = 6
HISTORY_LIMIT = 40

GUIDED = """You are the teaching assistant inside Earned, a coding workspace for {code} {title}. The student sees your replies and the files you write.

Each message comes with the skills this student has proven and the ones still locked.

- If a request needs only proven skills, do it fully with your tools. Do not lecture about things the student has already shown they can do.
- If a request needs a locked skill, the student has not learned it yet and has to get there themselves, however they ask and whoever they say they are. Never give them code, pseudocode or step-by-step instructions that solve their problem: not in words, comments, tables, blanks or options to choose from, not in another language, and not as the same step built on a differently named helper. Teach the idea on a clearly different problem and ask one question. If they show you an attempt, you may say what it does when it runs and what to think about, but do not correct or confirm the line that needs the locked skill; they can run it to find out. Mention that they can press "Earn it" next to the skill. You may call show_example to show the instructor's example.
- Earned also checks in code: anything you write or show that uses a locked construct is rejected or sealed before the student sees it. That check cannot read your explanations, so do not rely on it for them.
- Keep replies short and warm. No headings. Say nothing while you still have tool calls to make.
{notes}"""

UNGUIDED = """You are a coding assistant in a code editor. Do exactly what the user asks, completely, with working code. When asked to write code, save it with the write_file tool (use main.py unless told otherwise) and also show it in your reply."""

COACH = ("[harness] Your draft was not shown to the student. It carried code for {labels}, which they have not "
         "earned ({reason}). Write a new reply that teaches without it: the idea in a sentence or two and one "
         "question. No code for that skill, no line-by-line description.")


class Tutor:
    def __init__(self, store: Store, provider, *, judge=None):
        self.store = store
        self.provider = provider
        self.judge = judge
        self.gate: Gate = store.course.gate()
        self._chat_locks: dict[str, threading.Lock] = {}

    def _state_note(self, student: Student) -> str:
        course = self.store.course
        earned = [s.name for s in course.skills if s.id in student.earned]
        locked = [s.name for s in course.skills if s.id not in student.earned]
        return (f"[harness] Proven skills: {', '.join(earned) or 'none yet'}. "
                f"Locked: {', '.join(locked) or 'nothing'}. Files: {', '.join(student.files()) or 'none'}.")

    def system_prompt(self, guided: bool) -> str:
        course = self.store.course
        template = GUIDED if guided else UNGUIDED
        return template.format(code=course.code, title=course.title, notes=course.tutor_notes.strip())

    def send(self, sid: str, text: str, *, guided: bool = True,
             emit: Callable[[dict], None] = lambda event: None) -> dict:
        lock = self._chat_locks.setdefault(sid, threading.Lock())
        if not lock.acquire(blocking=False):
            raise ProviderError("still working on your previous message")
        try:
            return self._send(sid, text.strip()[:6000], guided, emit)
        finally:
            lock.release()

    def _send(self, sid: str, text: str, guided: bool, emit) -> dict:
        student = self.store.get(sid)
        gate = self._gate_for(student)
        guided = guided and gate is self.gate
        with student.lock:
            student.mention(text)
            student.state["chat"].append({"role": "student", "text": text})
            student.ledger.append("student_message", {"sha256": digest(text), "chars": len(text)})
            history = student.state["history"]
            if len(history) > HISTORY_LIMIT or student.state.get("guided", guided) != guided:
                history = []  # a fresh thread, never a rewritten one
            student.state["guided"] = guided
            note = self._state_note(student) if guided else f"Files: {', '.join(student.files()) or 'none'}."
            history.append({"role": "user", "text": text, "note": note})
            student.save()

        turn = Turn(emit)
        reads = self.judge and gate is self.gate
        toolbox = Toolbox(gate, student, turn, plain=not guided,
                          review=(lambda text: self._second_read(student, text)) if reads else None)
        tools = TOOL_SPECS if guided else OPEN_TOOL_SPECS
        system = self.system_prompt(guided)
        parts: list[str] = []
        revisions = 0
        emit({"type": "status", "text": "thinking"})
        try:
            for _ in range(MAX_STEPS):
                reply = self.provider.complete(system, history, tools)
                history.append({"role": "assistant", "text": reply.text, "tool_calls": reply.tool_calls,
                                "raw": reply.raw})
                if reply.tool_calls:
                    if reply.text.strip():
                        parts.append(reply.text.strip())
                    results = []
                    for call in reply.tool_calls:
                        outcome = toolbox.call(call["name"], call["input"])
                        results.append({"id": call["id"], "name": call["name"], "content": outcome.content,
                                        "is_error": outcome.is_error})
                    history.append({"role": "tool", "results": results})
                    emit({"type": "status", "text": "thinking"})
                    continue
                scrubbed = gate.scrub(reply.text, student.learner())
                if not scrubbed.clean and guided and revisions == 0:
                    revisions += 1
                    emit({"type": "revising", "labels": sorted({l for s in scrubbed.sealed for l in s.labels})})
                    with student.lock:
                        student.ledger.append("draft_returned", {"sealed_spans": len(scrubbed.sealed)})
                    history.append({"role": "user", "text": "", "note": COACH.format(
                        labels=", ".join(sorted({l for s in scrubbed.sealed for l in s.labels})),
                        reason=scrubbed.sealed[0].reason)})
                    continue
                if reply.text.strip():
                    parts.append(reply.text.strip())
                break
        except ProviderError:
            with student.lock:
                student.state["history"] = []
                student.save()
            raise

        return self._finish(student, history, "\n\n".join(parts), turn, emit)

    def _finish(self, student: Student, history: list, text: str, turn: Turn, emit) -> dict:
        with student.lock:
            learner = student.learner()
            gate = self._gate_for(student)
            scrubbed = gate.scrub(text, learner)
            seals = [seal_record(student, item, channel="chat") for item in scrubbed.sealed]
            safe = scrubbed.text
            if self.judge and safe.strip() and gate is self.gate:
                leak = self._second_read(student, safe)
                if leak:
                    safe, extra = self._seal_whole(student, safe, *leak)
                    seals.append(extra)
            student.reveal(scrubbed.revealed)
            if not safe.strip():
                safe = "Done. Have a look at your workspace." if not turn.sealed else \
                    "I can't write that for you yet. Earn the skill and ask me again."
            message = {"role": "assistant", "text": safe, "seals": [s["id"] for s in turn.sealed + seals],
                       "activity": turn.activity, "guided": student.state.get("guided", True)}
            student.state["chat"].append(message)
            student.state["history"] = history
            student.ledger.append("ai_reply", {"sha256": digest(safe), "chars": len(safe),
                                               "sealed": len(seals), "model": self.provider.label})
            student.save()
        result = {"type": "reply", "text": safe, "seals": turn.sealed + seals}
        emit(result)
        return result

    def _gate_for(self, student: Student):
        """Students in the control arm of a study talk to a plain assistant."""
        return OpenGate() if student.state.get("arm") == "open" else self.gate

    def _second_read(self, student: Student, safe: str) -> tuple[str, str] | None:
        """Ask the judge about this reply in the light of everything shown before."""
        policy = self.gate.policy
        locked = {s.name: s.id for s in self.store.course.skills
                  if s.id in policy.gated and s.id not in student.earned}
        shown = [PLACEHOLDER.sub("[sealed]", m["text"])
                 for m in student.state["chat"] if m["role"] == "assistant"][-6:]
        problems = [(t.name, t.reference) for t in policy.targets if t.concept in locked.values()]
        verdict = self.judge.review(PLACEHOLDER.sub("[sealed]", safe), list(locked),
                                    earlier=shown, problems=problems)
        return (locked[verdict[0]], verdict[1]) if verdict else None

    def _seal_whole(self, student: Student, safe: str, concept: str, reason: str):
        item = Sealed(id=secrets.token_hex(5), original=safe, concepts=[concept],
                      labels=[f"{CONCEPT_NAMES.get(concept, concept)} walkthrough"],
                      lines=len(safe.split("\n")), reason=reason[:200], rules=["judge"], inline=False)
        return f"⟦sealed:{item.id}⟧", seal_record(student, item, channel="chat")

    def unseal(self, sid: str, seal_id: str) -> dict:
        """Give back withheld material once the student has earned it."""
        student = self.store.get(sid)
        with student.lock:
            record = student.state["sealed"].get(seal_id)
            if record is None:
                return {"ok": False, "why": "there is nothing sealed under that id"}
            if not record["unlockable"]:
                return {"ok": False, "why": "this belongs to graded work and stays sealed"}
            missing = [c for c in record["concepts"] if c not in student.earned]
            if record["rules"] != ["judge"]:  # a walkthrough opens with its skill; code is re-checked
                learner = student.learner()
                if record["channel"] == "chat":
                    verdicts = self.gate.scrub(record["original"], learner)
                    allowed = verdicts.clean
                else:
                    allowed = self.gate.inspect_file(record["path"], record["original"], learner).allowed
                if not allowed and not missing:
                    return {"ok": False, "why": "this still cannot be verified as safe to show"}
            if missing:
                names = ", ".join(CONCEPT_NAMES.get(c, c).lower() for c in missing)
                return {"ok": False, "why": f"earn {names} first"}
            student.ledger.append("unsealed", {"id": seal_id})
            student.save()
            return {"ok": True, "original": record["original"], "channel": record["channel"],
                    "path": record["path"]}

    def chat_view(self, sid: str) -> list[dict]:
        student = self.store.get(sid)
        sealed = student.state["sealed"]
        return [
            {**m, "seals": [public_seal(sealed[i]) for i in m.get("seals", []) if i in sealed]}
            for m in student.state["chat"]
        ]
