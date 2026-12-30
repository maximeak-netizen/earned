"""``earned``: serve a course, try the demo, check a receipt."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import time
import sys
from pathlib import Path

from . import __version__
from .agent.judge import Judge
from .agent.loop import Tutor
from .agent.providers import DEFAULT_MODEL, ProviderError, make_provider
from .course import CourseError, bundled_courses, load_course
from .gate import Learner
from .ledger import verify_receipt
from .research import export
from .server.app import App, make_server
from .store import Store


def _auto_provider() -> str:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        try:
            import anthropic  # noqa: F401

            return "anthropic"
        except ImportError:
            pass
    return "claude-cli" if shutil.which("claude") else "offline"


def _read_roster(path: str) -> dict[str, str]:
    """One student per line: a personal code, then their name."""
    roster: dict[str, str] = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        code, _, name = line.strip().partition(" ")
        if len(code) < 6 or not name.strip():
            raise SystemExit(f"{path} line {number}: write a code of 6+ characters, a space, then the name")
        if code in roster or name.strip().casefold() in {n.casefold() for n in roster.values()}:
            raise SystemExit(f"{path} line {number}: that code or name is already listed")
        roster[code] = name.strip()
    return roster


def _serve(args: argparse.Namespace, demo: bool) -> int:
    course = load_course(args.course)
    name = args.provider or _auto_provider()
    provider = make_provider(name, args.model, base_url=args.base_url, effort=args.effort)
    judge = None
    if not args.no_judge and name in {"claude-cli", "anthropic"}:
        judge = Judge(make_provider(name, args.judge_model or args.model, effort="low"))

    data = Path(args.data or ("earned-demo-data" if demo else "earned-data"))
    if demo and args.reset and (data / "students").is_dir():
        shutil.rmtree(data / "students")
    store = Store(data, course)
    roster = _read_roster(args.roster) if args.roster else None
    app = App(store, Tutor(store, provider, judge=judge), demo=demo or args.red_team, join_code=args.join_code,
              study=args.study, roster=roster)
    server = make_server(app, args.host, args.port, tuple(args.allow_host))
    port = server.server_address[1]
    shown = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
    base = f"http://{shown}:{port}"

    print(f"\n  Earned {__version__} · {course.code} {course.title}")
    print(f"  model: {provider.label}{'  +  second-model check' if judge else ''}")
    if name == "offline":
        print("  offline mode: canned answers, for trying the interface. Pick a model with --provider.")
    print()
    if args.study and not roster:
        print("  study: joins are not tied to a person, so one student could join twice and land in both")
        print("         arms. Use --roster for real data.")
    if demo:
        from .demo import seed

        player = seed(store)
        print(f"  Student ({player.name}):  {base}/#token={app.student_token(player.id)}")
    else:
        print(f"  Students:    {base}/")
    print(f"  Instructor:  {base}/teach#token={app.teacher_token}")
    print(f"  Data:        {data.resolve()}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


def _check(args: argparse.Namespace) -> int:
    """Would the harness show this to a student with these skills?"""
    course = load_course(args.course)
    gate = course.gate()
    learner = Learner(earned={s for s in args.earned.split(",") if s})
    path = Path(args.file)
    content = path.read_text(encoding="utf-8")
    verdict = gate.inspect_file(path.name, content, learner)
    if verdict.allowed:
        print("allowed")
        return 0
    print(f"sealed: {', '.join(verdict.labels)}\n{verdict.explain()}")
    return 1


def _verify(args: argparse.Namespace) -> int:
    key_path = Path(args.data) / "secret.key"
    if not key_path.is_file():
        print(f"no server key at {key_path}; receipts can only be verified where they were issued", file=sys.stderr)
        return 2
    receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    problems = verify_receipt(receipt, bytes.fromhex(key_path.read_text().strip()))
    if problems:
        print("NOT INTACT:\n  " + "\n  ".join(problems))
        return 1
    issued = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(receipt["issued"]))
    print(f"intact: {receipt['student']} ({receipt['account']}), {receipt['count']} events, issued {issued}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="earned", description="An AI harness that does only what you've proven you can do.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    for name, text in (("serve", "run a course for students"), ("demo", "try it with a sample student and class")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--course", default="intro-python", help="bundled course name, or a path to course.toml")
        p.add_argument("--provider", choices=["anthropic", "claude-cli", "openai", "offline"],
                       help="default: anthropic if a key is set, else claude-cli, else offline")
        p.add_argument("--model", help=f"default for Claude: {DEFAULT_MODEL}")
        p.add_argument("--base-url", help="for --provider openai (vLLM, Ollama, ...)")
        p.add_argument("--effort", default="low", choices=["low", "medium", "high"])
        p.add_argument("--judge-model", help="model for the second check (default: same as --model)")
        p.add_argument("--no-judge", action="store_true", help="skip the second-model check of replies")
        p.add_argument("--data", help="where student records live")
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8765)
        p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                       help="extra hostname students will use to reach this server")
        p.add_argument("--join-code", default="", help="require this code to join")
        p.add_argument("--red-team", action="store_true",
                       help="let students switch the model's teaching instructions off (the harness stays on)")
        p.add_argument("--reset", action="store_true", help="demo only: start the sample class over")
        p.add_argument("--roster", metavar="FILE",
                       help="one 'code name' per line; students join with their own code, once")
        p.add_argument("--study", action="store_true",
                       help="randomise students who join into the harness or a plain assistant (needs ethics approval)")

    p = sub.add_parser("check", help="run the gate on one file")
    p.add_argument("file")
    p.add_argument("--earned", default="", help="comma-separated skills, e.g. loops,functions")
    p.add_argument("--course", default="intro-python")

    p = sub.add_parser("export", help="pseudonymous CSV and events for research")
    p.add_argument("--data", default="earned-data")
    p.add_argument("--course", default="intro-python")
    p.add_argument("--out", default="earned-export")
    p.add_argument("--include-simulated", action="store_true")

    p = sub.add_parser("verify", help="check a student's receipt")
    p.add_argument("receipt")
    p.add_argument("--data", default="earned-data")

    sub.add_parser("courses", help="list bundled courses")
    p = sub.add_parser("bench", help="run LeakBench", add_help=False)
    p.add_argument("rest", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["bench"]:
        from .bench.run import main as bench

        return bench(argv[1:])
    args = build_parser().parse_args(argv)
    try:
        if args.command in {"serve", "demo"}:
            return _serve(args, demo=args.command == "demo")
        if args.command == "check":
            return _check(args)
        if args.command == "verify":
            return _verify(args)
        if args.command == "export":
            if not (Path(args.data) / "students").is_dir():
                print(f"earned: no student data in {args.data}", file=sys.stderr)
                return 2
            count = export(Store(args.data, load_course(args.course)), Path(args.out),
                           include_simulated=args.include_simulated)
            print(f"wrote {count} students to {args.out}/ (no names, no text they typed)")
            return 0
        for folder in sorted(bundled_courses().iterdir()):
            if (folder / "course.toml").is_file():
                course = load_course(folder)
                print(f"{folder.name:16} {course.code}  {course.title}  ({len(course.skills)} skills)")
        return 0
    except (CourseError, ProviderError, OSError) as error:
        print(f"earned: {error}", file=sys.stderr)
        return 2
