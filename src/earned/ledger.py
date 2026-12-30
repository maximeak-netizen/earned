"""A hash-chained record of what the AI did and what the student proved.

Instead of guessing afterwards whether work was machine-written (AI detectors
cannot do this reliably), keep a record while it happens. Editing, removing or
reordering any event breaks the chain; the instructor's key signs the head, so
a receipt cannot be rebuilt from scratch either.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

FORMAT = "earned-receipt/1"
GENESIS = "0" * 64


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _link(previous: str, event: dict) -> str:
    body = {k: v for k, v in event.items() if k != "hash"}
    return hashlib.sha256(previous.encode() + canonical(body)).hexdigest()


class Ledger:
    def __init__(self, path: Path, key: bytes):
        self.path = Path(path)
        self.key = key
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def events(self) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").split("\n")
        return [json.loads(line) for line in lines if line.strip()]

    def append(self, kind: str, data: dict, when: float | None = None) -> dict:
        events = self.events()
        previous = events[-1]["hash"] if events else GENESIS
        event = {"seq": len(events), "ts": round(when or time.time(), 3), "type": kind, "data": data,
                 "prev": previous}
        event["hash"] = _link(previous, event)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical(event).decode() + "\n")
        return event

    def receipt(self, student: str, course: str, account: str) -> dict:
        events = self.events()
        head = events[-1]["hash"] if events else GENESIS
        claim = {"format": FORMAT, "student": student, "account": account, "course": course,
                 "issued": round(time.time(), 3), "count": len(events), "head": head}
        return {**claim, "events": events, "signature": _sign(self.key, claim)}


def _sign(key: bytes, claim: dict) -> str:
    return hmac.new(key, canonical(claim), hashlib.sha256).hexdigest()


def verify_receipt(receipt: dict, key: bytes) -> list[str]:
    """Return the problems found. An empty list means the receipt is intact."""
    try:
        if receipt["format"] != FORMAT:
            return [f"unknown receipt format {receipt['format']!r}"]
        claim = {k: receipt[k] for k in ("format", "student", "account", "course", "issued", "count", "head")}
        events, signature = receipt["events"], receipt["signature"]
    except (KeyError, TypeError):
        return ["this file is not an Earned receipt"]
    problems = []
    if not hmac.compare_digest(_sign(key, claim), str(signature)):
        problems.append("signature does not match: not issued by this server, or the header was edited")
    previous = GENESIS
    for index, event in enumerate(events):
        if event.get("seq") != index or event.get("prev") != previous or _link(previous, event) != event.get("hash"):
            problems.append(f"chain broken at event {index}: an entry was edited, removed or reordered")
            break
        previous = event["hash"]
    else:
        if len(events) != claim["count"] or previous != claim["head"]:
            problems.append("events are missing from the end of the record")
    return problems
