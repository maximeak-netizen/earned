"""Parent side of the sandbox: start the child, enforce a wall clock, read back."""

from __future__ import annotations

import json
import math
import os
import secrets
import signal
import subprocess
import sys
import threading
import tempfile
from pathlib import Path

CHILD = Path(__file__).with_name("sandbox_child.py")
TIMEOUT = 6.0


def run_job(job: dict, timeout: float = TIMEOUT) -> dict:
    nonce = "@@" + secrets.token_hex(16)
    payload = json.dumps({**job, "nonce": nonce})
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONHASHSEED": "0"}
    if os.name == "nt":
        env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
    with tempfile.TemporaryDirectory(prefix="earned-run-") as workdir:
        process = subprocess.Popen(
            [sys.executable, "-I", "-S", str(CHILD)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=workdir, env=env, text=True, encoding="utf-8", start_new_session=True,
        )
        try:
            out, _ = process.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(process)
            process.communicate()
            return {"ok": False, "error": "Timed out. Is there a loop or recursion that never ends?", "output": ""}
    for line in reversed(out.split("\n")):
        if line.startswith(nonce):
            return json.loads(line[len(nonce):])
    return {"ok": False, "error": "The program stopped unexpectedly (too much memory or CPU?)", "output": ""}


# a class hammering Run shares the machine instead of taking it down
_SLOTS = threading.BoundedSemaphore(max(4, os.cpu_count() or 4))


def passes(got, expected) -> bool:
    """Is a returned value the expected one? Judged here, never in the child."""
    if isinstance(expected, bool) != isinstance(got, bool):
        return False
    if isinstance(expected, float) and isinstance(got, (int, float)):
        return math.isclose(got, expected)
    return got == expected


def run_tests(code: str, function: str, cases: list, timeout: float = TIMEOUT) -> dict:
    """Run a function over ``cases`` of (args, expected). Only the args go in."""
    reply = run_job({"mode": "tests", "code": code, "function": function,
                     "inputs": [args for args, _ in cases]}, timeout)
    if reply["ok"]:
        results = reply.get("results", [])
        if len(results) != len(cases):
            return {"ok": False, "error": "The program did not report a result for every test.", "output": ""}
        for result, (_, expected) in zip(results, cases):
            result["passed"] = "error" not in result and passes(result.get("got"), expected)
    return reply


def _kill(process: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
