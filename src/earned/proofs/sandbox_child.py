"""Runs one piece of student code. Started as a separate, isolated process.

Reads a job as JSON on stdin and writes one JSON line, prefixed by the job's
nonce, on stdout. Standalone on purpose: it imports nothing from Earned.

Two layers keep student code away from the server:

1. On Linux (x86-64 and arm64) a seccomp filter makes the kernel refuse file
   access, new processes, sockets and signals. This holds even if the student
   escapes Python's own guards.
2. Everywhere, Python audit hooks refuse the same things with a readable error.
   On its own this layer can be escaped, so on macOS and Windows run the whole
   server inside a container or VM.

The expected answers to tests never enter this process.
"""

from __future__ import annotations

import builtins
import copy
import io
import json
import struct
import sys

ALLOWED_IMPORTS = {
    "math", "random", "string", "itertools", "functools", "collections", "re",
    "operator", "heapq", "bisect", "typing", "dataclasses", "statistics", "time",
}
OUTPUT_LIMIT = 4000
FILENAME = "<student>"


class SandboxViolation(Exception):
    pass


def limit_resources() -> None:
    try:
        import resource
    except ImportError:  # Windows: the parent's timeout still applies
        return
    for name, value in (
        ("RLIMIT_CPU", 3),
        ("RLIMIT_AS", 512 * 1024 * 1024),
        ("RLIMIT_FSIZE", 0),
        ("RLIMIT_NOFILE", 32),
        ("RLIMIT_CORE", 0),
    ):
        try:
            resource.setrlimit(getattr(resource, name), (value, value))
        except (ValueError, OSError, AttributeError):
            pass


# syscall numbers the kernel should refuse once student code is about to run
_DENIED = {
    "x86_64": (0xC000003E, (
        2, 257, 437, 85,  # open, openat, openat2, creat
        59, 322, 56, 57, 58, 435,  # execve(at), clone, fork, vfork, clone3
        41, 42, 53,  # socket, connect, socketpair
        62, 200, 234, 424, 434, 438,  # kill, tkill, tgkill, pidfd_*
        101, 310, 311,  # ptrace, process_vm_readv/writev
        76, 77, 82, 83, 84, 86, 87, 88, 90, 91, 92, 93, 94, 133, 258, 259, 260, 263, 264, 265, 266, 268, 316,
        141, 144, 203, 302, 303, 304, 319, 321, 323, 425, 165,  # priority, prlimit, memfd, bpf, io_uring, mount
    )),
    "aarch64": (0xC00000B7, (
        56, 437,  # openat, openat2
        221, 281, 220, 435,  # execve(at), clone, clone3
        198, 199, 203,  # socket, socketpair, connect
        129, 130, 131, 424, 434, 438,  # kill, tkill, tgkill, pidfd_*
        117, 270, 271,  # ptrace, process_vm_readv/writev
        33, 34, 35, 36, 37, 38, 45, 46, 52, 53, 54, 55, 276,
        140, 119, 122, 261, 264, 265, 279, 280, 282, 425, 40,
    )),
}


def seal_off() -> bool:
    """Ask the kernel to refuse the dangerous syscalls. Linux only."""
    if not sys.platform.startswith("linux"):
        return False
    import ctypes
    import os

    machine = os.uname().machine
    if machine not in _DENIED:
        return False
    arch, denied = _DENIED[machine]
    load, equal, at_least, ret = 0x20, 0x15, 0x35, 0x06
    allow, refuse, kill = 0x7FFF0000, 0x00050000 | 1, 0x80000000  # refuse with EPERM
    # layout: check arch, load number, comparisons, allow, refuse
    checks = ([(at_least, 0x40000000)] if machine == "x86_64" else []) + [(equal, nr) for nr in denied]
    program = [(load, 0, 0, 4), (equal, 1, 0, arch), (ret, 0, 0, kill), (load, 0, 0, 0)]
    program += [(code, len(checks) - i, 0, value) for i, (code, value) in enumerate(checks)]
    program += [(ret, 0, 0, allow), (ret, 0, 0, refuse)]
    packed = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *line) for line in program))

    class Program(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    filter_ = Program(len(program), ctypes.cast(packed, ctypes.c_void_p))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        return False
    return libc.prctl(22, 2, ctypes.byref(filter_), 0, 0) == 0  # PR_SET_SECCOMP, filter mode


class Refused(PermissionError):
    """An OSError, so library code that merely wanted to peek at a file copes."""


def install_guard() -> None:
    blocked = ("socket.", "subprocess.", "ctypes.", "shutil.", "urllib.", "http.", "ftplib.",
               "smtplib.", "webbrowser.", "sqlite3.", "mmap.", "os.system", "os.exec", "os.spawn",
               "os.fork", "os.posix_spawn", "os.kill", "os.remove", "os.rename", "os.mkdir",
               "os.rmdir", "os.link", "os.symlink", "os.chmod", "os.chown", "os.truncate",
               "os.putenv", "os.listdir", "os.scandir", "os.chdir", "pty.", "gc.", "resource.",
               "signal.", "import")
    loader = sys.modules.get("_imp")
    for name in ("create_builtin", "create_dynamic", "exec_builtin", "exec_dynamic"):
        if loader is not None and hasattr(loader, name):
            delattr(loader, name)

    def hook(event: str, args: tuple) -> None:
        if event.startswith(blocked):
            raise SandboxViolation(f"not allowed in the classroom sandbox: {event}")
        if event == "open":  # every open: allowed modules are already loaded
            raise Refused("files are not available in the classroom sandbox")

    sys.addaudithook(hook)


def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if globals is not None and globals.get("__name__") == "__main__" and name.split(".")[0] not in ALLOWED_IMPORTS:
        raise SandboxViolation(f"importing '{name}' is not available in the classroom sandbox")
    return __import__(name, globals, locals, fromlist, level)


def no_input(prompt: str = "") -> str:
    raise SandboxViolation("input() is not available here; call your function with a value instead")


class Capped(io.StringIO):
    def write(self, text: str) -> int:
        room = OUTPUT_LIMIT - self.tell()
        if room > 0:
            super().write(text[:room])
        return len(text)


def namespace() -> dict:
    safe = dict(vars(builtins))
    safe.update(__import__=guarded_import, input=no_input, open=_no_open, exit=_no_exit, quit=_no_exit)
    return {"__builtins__": safe, "__name__": "__main__"}


def _no_open(*args, **kwargs):
    raise SandboxViolation("files are not available in the classroom sandbox")


def _no_exit(*args):
    raise SandboxViolation("exit() is not available here")


def jsonable(value):
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError, OverflowError, RecursionError):
        return {"__repr__": repr(value)[:200]}


def describe(error: BaseException) -> str:
    line = None
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == FILENAME:
            line = tb.tb_lineno
        tb = tb.tb_next
    where = f" (line {line})" if line else ""
    return f"{type(error).__name__}: {error}{where}"[:400]


def trace(function, args, question: dict, probe: dict) -> dict:
    """Measure what the student's own code does, so no model grades it."""
    name = function.__name__
    code_file = FILENAME
    stats = {"calls": 0, "depth": 0, "max_depth": 0, "iterations": 0, "return_line": None, "value": None}
    body_line, variable, after = probe.get("body_line"), probe.get("variable"), probe.get("after")
    captured = {"done": False}

    def local(frame, event, arg):
        if event == "line" and body_line and frame.f_lineno == body_line:
            if variable and not captured["done"] and stats["iterations"] == after:
                stats["value"] = jsonable(copy.deepcopy(frame.f_locals.get(variable)))
                captured["done"] = True
            stats["iterations"] += 1
        elif event == "return":
            if frame.f_code.co_name == name:
                stats["depth"] -= 1
                stats["return_line"] = frame.f_lineno
                if variable and not captured["done"] and stats["iterations"] == after:
                    stats["value"] = jsonable(frame.f_locals.get(variable))
                    captured["done"] = True
        return local

    def tracer(frame, event, arg):
        if frame.f_code.co_filename != code_file:
            return None
        if event == "call" and frame.f_code.co_name == name:
            stats["calls"] += 1
            stats["depth"] += 1
            stats["max_depth"] = max(stats["max_depth"], stats["depth"])
        return local

    sys.settrace(tracer)
    try:
        result = function(*copy.deepcopy(args))
    finally:
        sys.settrace(None)
    stats["result"] = jsonable(result)
    return stats


def main() -> None:
    job = json.loads(sys.stdin.read())
    nonce = job.pop("nonce")
    real_out = sys.stdout
    captured = Capped()
    sys.stdout = sys.stderr = captured
    sys.stdin = io.StringIO("")
    sys.setrecursionlimit(1200)
    for name in sorted(ALLOWED_IMPORTS):
        __import__(name)  # now, while files can still be read
    limit_resources()
    compiled = None
    reply: dict = {"ok": True}
    scope = namespace()
    try:
        compiled = compile(job["code"], FILENAME, "exec")
        seal_off()
        install_guard()
        exec(compiled, scope)
        mode = job["mode"]
        if mode != "run":
            function = scope.get(job["function"])
            if not callable(function):
                raise NameError(f"define a function called {job['function']}")
            if mode == "tests":
                results = []
                for args in job["inputs"]:
                    try:
                        results.append({"got": jsonable(function(*copy.deepcopy(args)))})
                    except BaseException as error:  # the student needs to see it
                        results.append({"error": describe(error)})
                reply["results"] = results
            elif mode == "eval":
                reply["values"] = [jsonable(function(*copy.deepcopy(a))) for a in job["inputs"]]
            elif mode == "trace":
                reply["stats"] = trace(function, job["args"], job.get("question", {}), job.get("probe", {}))
    except BaseException as error:
        sys.settrace(None)
        reply = {"ok": False, "error": describe(error)}
    reply["output"] = captured.getvalue()
    real_out.write(nonce + json.dumps(reply) + "\n")
    real_out.flush()


if __name__ == "__main__":
    main()
