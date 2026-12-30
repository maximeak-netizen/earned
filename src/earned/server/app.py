"""A small web server for one course. Standard library only.

It binds to localhost unless told otherwise. Because it runs student code, every
state-changing request needs a token in a custom header (so another web page
cannot forge one) and the Host header is checked (so DNS rebinding cannot reach
it).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ..agent.loop import Tutor
from ..agent.providers.base import ProviderError
from ..gate import CONCEPT_NAMES, PLACEHOLDER
from ..ledger import digest, verify_receipt
from ..proofs.sandbox import run_job
from ..proofs.verify import answer_matches, check_submission, defense_question
from ..research import ARMS
from ..store import Store, StoreError, Student

STATIC = Path(__file__).parent / "static"
MAX_BODY = 256_000
MAX_CHAT = 8_000
DEFENSE_SECONDS = 60

TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml",
         ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class App:
    """Everything the routes need. One per server."""

    def __init__(self, store: Store, tutor: Tutor, *, demo: bool = False, join_code: str = "",
                 study: bool = False, roster: dict[str, str] | None = None):
        self.store, self.tutor, self.demo, self.join_code = store, tutor, demo, join_code
        self.study = study
        self.roster = roster or {}  # personal code -> student name
        self._records: dict[str, tuple] = {}  # student id -> (ledger stamp, intact, events)
        self.pending: dict[str, dict] = {}  # student id -> open defense question
        self.lock = threading.Lock()

    # -- tokens ---------------------------------------------------------------

    def _mac(self, text: str) -> str:
        return hmac.new(self.store.key, text.encode(), hashlib.sha256).hexdigest()[:32]

    def student_token(self, sid: str) -> str:
        return f"{sid}.{self._mac('student:' + sid)}"

    @property
    def teacher_token(self) -> str:
        return "teacher." + self._mac("teacher")

    def student_for(self, token: str) -> Student:
        sid, _, mac = token.partition(".")
        if sid == "teacher" or not hmac.compare_digest(mac.encode(), self._mac("student:" + sid).encode()):
            raise ApiError(401, "sign in again")
        return self.store.get(sid)

    def require_teacher(self, token: str) -> None:
        if not hmac.compare_digest(token.encode(), self.teacher_token.encode()):
            raise ApiError(401, "that is not the instructor link")

    # -- student ---------------------------------------------------------------

    def join(self, body: dict) -> dict:
        name, code = str(body.get("name", "")).strip(), str(body.get("code", "")).strip()
        if self.roster:  # the code says who you are, and works once
            name = next((n for c, n in self.roster.items() if hmac.compare_digest(c.encode(), code.encode())), "")
            if not name:
                raise ApiError(403, "that personal code is not right")
        elif self.join_code and not hmac.compare_digest(code.encode(), self.join_code.encode()):
            raise ApiError(403, "that class code is not right")
        if not name:
            raise ApiError(400, "tell us your name")
        with self.lock:
            wanted = " ".join(name[:60].split()).casefold()
            if any(" ".join(s.name.split()).casefold() == wanted for s in self.store.all()):
                raise ApiError(409, f"someone called {name[:60]} has already joined. If that was you, use the "
                                    "browser you joined with; otherwise add a surname or initial")
            student = self.store.enroll(name, arm=self._assign_arm())
        return {"token": self.student_token(student.id)}

    def _assign_arm(self) -> str:
        """Random, but never letting the two arms drift more than one apart."""
        if not self.study:
            return ARMS[0]
        sizes = {arm: 0 for arm in ARMS}
        for student in self.store.all():
            if not student.state["simulated"]:
                sizes[student.state.get("arm", ARMS[0])] += 1
        smallest = min(sizes.values())
        return secrets.choice([arm for arm, size in sizes.items() if size == smallest])

    def state(self, student: Student) -> dict:
        course = self.store.course
        with student.lock:
            earned = student.earned
            available = course.available(earned)
            attempts = student.state["attempts"]
            skills = [
                {"id": s.id, "name": s.name, "summary": s.summary, "requires": list(s.requires),
                 "status": "earned" if s.id in earned else "available" if s.id in available else "locked",
                 "tries": attempts.get(s.id, {}).get("tries", 0),
                 "how": student.state["earned"].get(s.id, {}).get("how", "")}
                for s in course.skills
            ]
            files = student.files()
            return {
                "student": {"id": student.id, "name": student.name},
                "course": {"code": course.code, "title": course.title, "skills": skills},
                "files": files,
                "provenance": {name: student.provenance(name) for name in files},
                "chat": self.tutor.chat_view(student.id),
                "model": self.tutor.provider.label,
                "judge": self.tutor.judge is not None,
                "demo": self.demo,
                "stats": student.state["stats"],
                "record": {"events": len(student.ledger.events())},
            }

    def save_file(self, student: Student, body: dict) -> dict:
        with student.lock:
            name = str(body.get("name", "main.py"))
            content = str(body.get("content", "")).replace("\r\n", "\n")
            if content != student.files().get(name):
                student.write(name, content, "you", str(body.get("pasted", "")))
            return {"provenance": student.provenance(name)}

    def run_file(self, student: Student, body: dict) -> dict:
        if self._question_open(student):
            raise ApiError(409, "running code is paused while your defence question is open")
        with student.lock:
            code = student.read(str(body.get("name", "main.py")))
        reply = run_job({"mode": "run", "code": code})
        output = reply.get("output", "")
        if not reply["ok"]:
            output = (output + "\n" + reply["error"]).strip()
        return {"ok": reply["ok"], "output": output[:4000]}

    def chat(self, student: Student, body: dict, emit) -> None:
        text = str(body.get("text", "")).strip()
        if not text:
            raise ApiError(400, "say something first")
        if len(text) > MAX_CHAT:
            raise ApiError(413, f"that message is over {MAX_CHAT} characters; send a smaller piece")
        if self._question_open(student):
            raise ApiError(409, "the assistant is closed while your defence question is open")
        guided = not (self.demo and body.get("guided") is False)
        self.tutor.send(student.id, text, guided=guided, emit=emit)

    def _question_open(self, student: Student) -> bool:
        question = self.pending.get(student.id)
        return bool(question and question["expires"] > time.time())

    def unseal(self, student: Student, body: dict) -> dict:
        return self.tutor.unseal(student.id, str(body.get("id", "")))

    # -- proofs ------------------------------------------------------------------

    def challenge(self, student: Student, skill_id: str) -> dict:
        skill = self.store.course.skill(skill_id)
        if skill is None:
            raise ApiError(404, "no such skill")
        with student.lock:
            if skill.id not in student.earned:
                missing = [CONCEPT_NAMES[r].lower() for r in skill.requires if r not in student.earned]
                if missing:
                    raise ApiError(403, f"earn {', '.join(missing)} first")
            tries = student.state["attempts"].get(skill.id, {}).get("tries", 0)
        chosen = skill.challenges[tries % len(skill.challenges)]
        return {"skill": {"id": skill.id, "name": skill.name},
                "challenge": {"id": chosen.id, "title": chosen.title, "prompt": chosen.prompt,
                              "starter": chosen.starter},
                "seconds": DEFENSE_SECONDS}

    def prove(self, student: Student, body: dict) -> dict:
        challenge = self.store.course.challenge(str(body.get("challenge", "")))
        if challenge is None:
            raise ApiError(404, "no such challenge")
        code = str(body.get("code", ""))[:8000]
        if not code.strip():
            raise ApiError(400, "write your solution first")
        with student.lock:
            skill = self.store.course.skill(challenge.skill)
            if not set(skill.requires) <= student.earned:
                raise ApiError(403, "earn the earlier skills first")
            revealed = set(student.state["revealed"])
        report = check_submission(code, challenge, revealed=revealed, pasted=int(body.get("pasted", 0) or 0))
        result = {"checks": [c.__dict__ for c in report.checks], "passed": report.passed,
                  "output": report.output[:1500]}
        with student.lock:
            attempts = student.state["attempts"].setdefault(challenge.skill, {"tries": 0, "passed": False})
            attempts["tries"] += 1
            student.ledger.append("proof_submitted", {
                "skill": challenge.skill, "challenge": challenge.id, "sha256": digest(code),
                "passed": report.passed, "failed": [c.id for c in report.checks if not c.passed],
            })
            student.save()
        if report.passed:
            question = defense_question(code, challenge)
            self.pending[student.id] = {
                "skill": challenge.skill, "challenge": challenge.id, "answer": question.answer,
                "expires": time.time() + DEFENSE_SECONDS + 3, "code_sha256": digest(code),
            }
            result["question"] = {"kind": question.kind, "prompt": question.prompt, "seconds": DEFENSE_SECONDS}
        return result

    def answer(self, student: Student, body: dict) -> dict:
        with self.lock:
            question = self.pending.pop(student.id, None)
        if question is None:
            raise ApiError(409, "there is no open question; submit your proof again")
        late = time.time() > question["expires"]
        correct = not late and answer_matches(str(body.get("answer", "")), question["answer"])
        skill = question["skill"]
        with student.lock:
            student.ledger.append("defense_answered", {"skill": skill, "correct": correct, "late": late})
            if not correct:
                student.save()
                return {"correct": False, "late": late}
            student.state["attempts"].setdefault(skill, {"tries": 1, "passed": False})["passed"] = True
            student.grant(skill, {"how": "proof", "challenge": question["challenge"],
                                  "code_sha256": question["code_sha256"]})
            opened = [i for i, r in student.state["sealed"].items()
                      if r["unlockable"] and skill in r["concepts"] and set(r["concepts"]) <= student.earned]
        return {"correct": True, "earned": skill, "name": CONCEPT_NAMES[skill], "opened": opened}

    def receipt(self, student: Student) -> dict:
        with student.lock:
            return student.ledger.receipt(student.name, self.store.course.id, student.id)

    # -- instructor ------------------------------------------------------------

    def overview(self) -> dict:
        course = self.store.course
        students, feed = [], []
        stuck = {s.id: {"tries": 0, "students": 0, "earned": 0} for s in course.skills}
        for student in self.store.all():
            with student.lock:
                state = student.state
                intact, events = self._record(student)
                cells = {}
                for skill in course.skills:
                    attempt = state["attempts"].get(skill.id, {})
                    earned = skill.id in student.earned
                    cells[skill.id] = {"earned": earned, "tries": attempt.get("tries", 0),
                                       "how": state["earned"].get(skill.id, {}).get("how", "")}
                    stuck[skill.id]["tries"] += attempt.get("tries", 0)
                    stuck[skill.id]["students"] += bool(attempt.get("tries") and not earned)
                    stuck[skill.id]["earned"] += earned
                students.append({"id": student.id, "name": student.name, "simulated": state["simulated"],
                                 "skills": cells, "stats": state["stats"],
                                 "intact": intact,
                                 "last": events[-1]["ts"] if events else 0})
                for event in events[-60:]:
                    if event["type"] in {"sealed", "skill_earned", "proof_submitted", "defense_answered"}:
                        feed.append({"student": student.name, "simulated": state["simulated"],
                                     "ts": event["ts"], "type": event["type"], "data": event["data"]})
        feed.sort(key=lambda e: e["ts"], reverse=True)
        return {"course": {"code": course.code, "title": course.title,
                           "skills": [{"id": s.id, "name": s.name} for s in course.skills]},
                "students": students, "stuck": stuck, "feed": feed[:40], "model": self.tutor.provider.label}

    def _record(self, student: Student) -> tuple[bool, list]:
        """Re-check a student's record only when it has changed."""
        stat = student.ledger.path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns, student.name)
        cached = self._records.get(student.id)
        if not cached or cached[0] != stamp:
            receipt = student.ledger.receipt(student.name, self.store.course.id, student.id)
            cached = (stamp, not verify_receipt(receipt, self.store.key), receipt["events"])
            self._records[student.id] = cached
        return cached[1], cached[2]

    def verify(self, body: dict) -> dict:
        problems = verify_receipt(body.get("receipt"), self.store.key)
        receipt = body.get("receipt") if isinstance(body.get("receipt"), dict) else {}
        summary = {}
        if not problems:
            kinds: dict[str, int] = {}
            earned = []
            for event in receipt["events"]:
                kinds[event["type"]] = kinds.get(event["type"], 0) + 1
                if event["type"] == "skill_earned":
                    earned.append({"skill": event["data"]["skill"], "how": event["data"].get("how", "")})
            summary = {"student": receipt["student"], "account": receipt["account"], "issued": receipt["issued"],
                       "course": receipt["course"], "count": receipt["count"],
                       "kinds": kinds, "earned": earned}
        return {"problems": problems, "summary": summary}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # a whole class presses Start at once


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # a client that stops sending does not hold a thread for ever
    app: App
    allowed_hosts: set[str]
    server_version = "Earned"
    sys_version = ""

    def log_message(self, format, *args):  # keep the terminal quiet
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    # -- plumbing ------------------------------------------------------------

    def _headers(self, status: int, content_type: str, length: int | None = None, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _json(self, value, status: int = 200, extra: dict | None = None):
        body = json.dumps(value, ensure_ascii=False).encode()
        self._headers(status, "application/json; charset=utf-8", len(body), extra)
        self.wfile.write(body)

    def _body(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "send JSON")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as error:
            raise ApiError(400, "bad Content-Length") from error
        if not 0 <= length <= MAX_BODY:  # a negative length would read without limit
            raise ApiError(413, "that is too large")
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ApiError(400, "that is not JSON") from error
        if not isinstance(value, dict):
            raise ApiError(400, "send an object")
        return value

    def _dispatch(self, method: str):
        try:
            if self.headers.get("Host", "").lower() not in self.allowed_hosts:
                raise ApiError(421, "unexpected Host header")
            url = urlsplit(self.path)
            if url.path.startswith("/api/"):
                self._api(method, url.path[5:], parse_qs(url.query))
            elif method == "GET":
                self._static(url.path)
            else:
                raise ApiError(404, "nothing here")
        except ApiError as error:
            self._json({"error": error.message}, error.status)
        except StoreError as error:
            self._json({"error": str(error)}, 400)
        except ProviderError as error:
            self._json({"error": str(error)}, 502)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:  # never leak a traceback to the browser
            print(f"[earned] {method} {self.path}: {type(error).__name__}: {error}")
            self._json({"error": "something went wrong on the server"}, 500)

    def _static(self, path: str):
        name = {"/": "index.html", "/teach": "teach.html"}.get(path, path.removeprefix("/static/"))
        target = (STATIC / name).resolve()
        if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
            raise ApiError(404, "nothing here")
        body = target.read_bytes()
        self._headers(200, TYPES.get(target.suffix, "application/octet-stream"), len(body))
        self.wfile.write(body)

    def _api(self, method: str, route: str, query: dict):
        app, token = self.app, self.headers.get("X-Earned-Token", "")
        if method == "POST" and route == "join":
            return self._json(app.join(self._body()))
        if method == "GET" and route == "boot":
            course = app.store.course
            return self._json({"course": {"code": course.code, "title": course.title},
                               "needs_code": bool(app.join_code or app.roster)})
        if route.startswith("teacher/"):
            app.require_teacher(token)
            if method == "GET" and route == "teacher/overview":
                return self._json(app.overview())
            if method == "POST" and route == "teacher/verify":
                return self._json(app.verify(self._body()))
            raise ApiError(404, "nothing here")

        student = app.student_for(token)
        if method == "GET":
            if route == "state":
                return self._json(app.state(student))
            if route == "challenge":
                return self._json(app.challenge(student, query.get("skill", [""])[0]))
            if route == "receipt":
                return self._json(app.receipt(student), extra={
                    "Content-Disposition": f'attachment; filename="receipt-{student.id}.json"'})
        elif method == "POST":
            body = self._body()
            if route == "chat":
                return self._stream(student, body)
            handler = {"files": app.save_file, "run": app.run_file, "prove": app.prove,
                       "answer": app.answer, "unseal": app.unseal}.get(route)
            if handler:
                return self._json(handler(student, body))
        raise ApiError(404, "nothing here")

    def _stream(self, student: Student, body: dict):
        """One JSON event per line, as the turn happens."""
        started = False
        gone = False

        def emit(event: dict) -> None:
            nonlocal started, gone
            if gone:
                return  # finish the turn anyway so the record stays consistent
            try:
                if not started:
                    started = True
                    self._headers(200, "application/x-ndjson; charset=utf-8")
                self.wfile.write(json.dumps(event, ensure_ascii=False).encode() + b"\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                gone = True

        try:
            self.app.chat(student, body, emit)
        except (ProviderError, StoreError) as error:
            if not started:
                raise
            emit({"type": "error", "error": str(error)})


def make_server(app: App, host: str = "127.0.0.1", port: int = 8765,
                extra_hosts: tuple[str, ...] = ()) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"app": app, "allowed_hosts": set()})
    server = Server((host, port), handler)
    actual = server.server_address[1]
    names = {"127.0.0.1", "localhost", host.lower(), *(h.lower() for h in extra_hosts)}
    handler.allowed_hosts = {f"{n}:{actual}" for n in names} | ({*names} if actual in (80, 443) else set())
    # behind a TLS proxy the browser sends the public name with no port
    handler.allowed_hosts |= {h.lower() for h in extra_hosts}
    return server


__all__ = ["App", "ApiError", "Handler", "make_server", "PLACEHOLDER"]
