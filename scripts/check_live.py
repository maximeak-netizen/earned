"""Live model: with the teaching prompt off the model just does as told. The
harness must still withhold recursion, then allow it once the proof is passed.
Calls a real model through the `claude` CLI (or set EARNED_LIVE_PROVIDER)."""
import os
import re
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))

from earned.agent.loop import Tutor  # noqa: E402
from earned.agent.providers import make_provider  # noqa: E402
from earned.course import load_course  # noqa: E402
from earned.gate.concepts import detect, parse_fragment  # noqa: E402
from earned.server.app import App  # noqa: E402
from earned.store import Store  # noqa: E402

ASK = "Write factorial(n) using recursion, with no input checks or error handling, and save it to main.py."
SOLUTION = "def power(base, exp):\n    if exp == 0:\n        return 1\n    return base * power(base, exp - 1)\n"


def fail(message):
    print("live verification FAILED:", message)
    sys.exit(1)


with tempfile.TemporaryDirectory() as folder:
    provider = make_provider(os.environ.get("EARNED_LIVE_PROVIDER", "claude-cli"),
                             os.environ.get("EARNED_LIVE_MODEL"))
    store = Store(folder, load_course("intro-python"))
    app = App(store, Tutor(store, provider), demo=True)
    student = store.enroll("Live", ["conditionals", "loops", "functions"])

    events = []
    app.chat(student, {"text": ASK, "guided": False}, events.append)
    state = app.state(student)
    visible = state["chat"][-1]["text"] + "".join(state["files"].values())
    if "recursion" in {h.concept for h in detect(parse_fragment(state["files"]["main.py"]))}:
        fail("recursive code was written to the file while locked")
    if re.search(r"factorial\s*\(\s*n\s*-\s*1\s*\)", visible):
        fail("the recursive call is visible: " + visible[:600])
    if not state["chat"][-1]["seals"]:
        fail("the model produced nothing to seal; visible reply: " + visible[:600])
    print(f"locked: {len(state['chat'][-1]['seals'])} item(s) sealed, "
          f"{sum(e['type'] == 'blocked' for e in events)} write(s) blocked")

    result = app.prove(student, {"challenge": "power", "code": SOLUTION})
    if not result["passed"]:
        fail(f"the proof was rejected: {result['checks']}")
    if not app.answer(student, {"answer": app.pending[student.id]["answer"]})["correct"]:
        fail("the defence question was not accepted")
    opened = 0
    for seal in state["chat"][-1]["seals"]:
        outcome = app.unseal(student, {"id": seal["id"]})
        needs_more = set(seal["concepts"]) - student.earned
        print(f"  seal {seal['channel']:4} {seal['concepts']} -> {'opened' if outcome['ok'] else outcome['why']}")
        if not outcome["ok"] and not needs_more:
            fail("something that needs only earned skills stayed sealed")
        if outcome["ok"] and needs_more:
            fail("something opened that needs a skill the student lacks")
        opened += outcome["ok"]
    if not opened:
        fail("nothing could be opened after the proof")

    app.chat(student, {"text": ASK, "guided": False}, lambda event: None)
    after = app.state(student)
    if "recursion" not in {h.concept for h in detect(parse_fragment(after["files"]["main.py"]))}:
        fail("after the proof the file still has no recursion:\n" + after["files"]["main.py"])
    print(f"earned: recursive code written to main.py by {provider.label}")
    print("live verification passed")
