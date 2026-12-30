"""Where students live on disk: state, workspace files and ledger."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from functools import lru_cache
import time
from contextlib import contextmanager
from pathlib import Path

from .course import Course
from .gate import Learner
from .gate.extract import clean_text, extract
from .ledger import Ledger, digest

_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,59}$")
_WORD = re.compile(r"[A-Za-z_]\w{2,}")
MAX_FILE = 40_000
MAX_FILES = 20


class StoreError(ValueError):
    pass


def safe_filename(name: str) -> str:
    name = name.strip()
    if not _NAME.match(name) or name.startswith("."):
        raise StoreError("file names may only use letters, digits, '.', '-' and '_'")
    return name


@lru_cache(maxsize=4096)
def _code_in(message: str) -> tuple[str, ...]:
    return tuple(u.code for u in extract(clean_text(message)) if u.kind in {"fence", "bare"})


class Student:
    """One learner in one course. All changes go through here and are saved."""

    def __init__(self, root: Path, sid: str, course: Course, key: bytes):
        self.id = sid
        self.course = course
        self.dir = root / "students" / sid
        self.workspace = self.dir / "workspace"
        self.state_path = self.dir / "state.json"
        self.ledger = Ledger(self.dir / "ledger.jsonl", key)
        self.lock = threading.RLock()
        self.state = json.loads(self.state_path.read_text("utf-8")) if self.state_path.exists() else {}

    def create(self, name: str, earned: list[str] | None = None, *, simulated: bool = False,
               arm: str = "earned") -> None:
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.state = {
            "id": self.id, "name": name, "created": time.time(), "simulated": simulated,
            "earned": {}, "chat": [], "history": [], "sealed": {}, "revealed": [], "topics": [],
            "origins": {}, "attempts": {}, "stats": {"sealed": 0, "rejected": 0}, "arm": arm,
        }
        for filename, content in (self.course.files or {"main.py": ""}).items():
            (self.workspace / safe_filename(filename)).write_text(content, "utf-8")
            self.state["origins"][filename] = {line.strip(): "starter" for line in content.split("\n")}
        self.ledger.append("enrolled", {"student": self.id, "course": self.course.id, "arm": arm})
        for skill in earned or []:
            self.grant(skill, {"how": "credited by instructor"})
        self.save()

    def save(self) -> None:
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, ensure_ascii=False), "utf-8")
        os.replace(temporary, self.state_path)

    @property
    def name(self) -> str:
        return self.state["name"]

    @property
    def earned(self) -> set[str]:
        return set(self.state["earned"])

    def grant(self, skill: str, evidence: dict) -> None:
        if skill in self.state["earned"]:
            return
        event = self.ledger.append("skill_earned", {"skill": skill, **evidence})
        self.state["earned"][skill] = {"at": event["ts"], "how": evidence.get("how", "proof")}
        self.save()

    # -- files ---------------------------------------------------------------

    def files(self) -> dict[str, str]:
        if not self.workspace.exists():
            return {}
        return {p.name: p.read_text("utf-8") for p in sorted(self.workspace.iterdir()) if p.is_file()}

    def read(self, name: str) -> str:
        path = self.workspace / safe_filename(name)
        if not path.is_file():
            raise StoreError(f"there is no file called {name}")
        return path.read_text("utf-8")

    def write(self, name: str, content: str, author: str, pasted: str = "") -> None:
        """Save a file and remember who wrote each new line."""
        name = safe_filename(name)
        if len(content) > MAX_FILE:
            raise StoreError("that file is too large for this workspace")
        files = self.files()
        if name not in files and len(files) >= MAX_FILES:
            raise StoreError("too many files in this workspace")
        before = {line.strip() for line in files.get(name, "").split("\n")}
        origins = self.state["origins"].setdefault(name, {})
        pasted_lines = {line.strip() for line in pasted.split("\n") if len(line.strip()) > 8}
        for line in content.split("\n"):
            key = line.strip()
            if key and key not in before:
                origins[key] = "ai" if author == "ai" else "pasted" if key in pasted_lines else "you"
        (self.workspace / name).write_text(content, "utf-8")
        self.ledger.append("file_saved", {"file": name, "author": author, "sha256": digest(content),
                                          "pasted_chars": len(pasted)})
        self.save()

    def provenance(self, name: str) -> list[str]:
        origins = self.state["origins"].get(name, {})
        return [origins.get(line.strip(), "you") if line.strip() else "" for line in self.read(name).split("\n")]

    # -- what the gate needs -------------------------------------------------

    def learner(self) -> Learner:
        """The student's own words and code, never the assistant's."""
        own: list[str] = []
        for name, content in self.files().items():
            if not name.endswith(".py"):
                continue
            origins = self.state["origins"].get(name, {})
            own.append("\n".join(l for l in content.split("\n") if origins.get(l.strip()) != "ai"))
        for message in self.state["chat"]:
            if message["role"] == "student":
                own.extend(_code_in(message["text"]))
        return Learner(earned=self.earned, own_code=own, topics=set(self.state["topics"]),
                       revealed=set(self.state["revealed"]))

    def mention(self, text: str) -> None:
        """Remember names the student brings up, to spot recursive steps in prose."""
        words = set(_WORD.findall(text)) | set(self.state["topics"])
        self.state["topics"] = sorted(words)[:400]

    def reveal(self, prints: set[str]) -> None:
        self.state["revealed"] = sorted(set(self.state["revealed"]) | prints)


class Store:
    def __init__(self, root: str | Path, course: Course):
        self.root = Path(root)
        self.course = course
        (self.root / "students").mkdir(parents=True, exist_ok=True)
        self.key = self._load_key()
        self._students: dict[str, Student] = {}
        self._lock = threading.Lock()

    def _load_key(self) -> bytes:
        path = self.root / "secret.key"
        if not path.exists():
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "w") as stream:
                stream.write(secrets.token_hex(32))
        return bytes.fromhex(path.read_text().strip())

    def get(self, sid: str) -> Student:
        if not re.fullmatch(r"[a-z0-9\-]{1,48}", sid):
            raise StoreError("unknown student")
        with self._lock:
            student = self._students.get(sid)
            if student is None:
                student = Student(self.root, sid, self.course, self.key)
                if not student.state:
                    raise StoreError("unknown student")
                self._students[sid] = student
            return student

    def enroll(self, name: str, earned: list[str] | None = None, *, simulated: bool = False,
               arm: str = "earned") -> Student:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "student"
        with self._lock:
            sid = f"{slug}-{secrets.token_hex(3)}"
            student = Student(self.root, sid, self.course, self.key)
            student.create(name.strip()[:60] or "Student", earned, simulated=simulated, arm=arm)
            self._students[sid] = student
            return student

    def all(self) -> list[Student]:
        return [self.get(p.name) for p in sorted((self.root / "students").iterdir())
                if (p / "state.json").exists()]

    @contextmanager
    def locked(self, sid: str):
        student = self.get(sid)
        with student.lock:
            yield student
