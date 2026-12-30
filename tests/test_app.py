"""The server's rules, the second reader's wiring, and the study export."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from earned.agent.loop import Tutor
from earned.agent.providers.base import ModelTurn
from earned.course import load_course
from earned.research import export
from earned.server.app import App, ApiError
from earned.store import Store

RECURSIVE = "```python\ndef factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)\n```"
PROSE = ("Define factorial taking n. If n is one or less give back one. Otherwise give back n multiplied "
         "by what factorial returns for n minus one.")


class Says:
    """A model that always answers with the same text."""

    label = "test:says"

    def __init__(self, *texts):
        self.texts = list(texts)

    def complete(self, system, history, tools):
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return ModelTurn(text=text)


class Reader:
    def __init__(self, verdict=None):
        self.verdict, self.seen = verdict, []

    def review(self, reply, locked, *, earlier=(), problems=()):
        self.seen.append({"reply": reply, "locked": locked, "earlier": list(earlier)})
        return self.verdict


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(self.folder.name, load_course("intro-python"))

    def app(self, provider, judge=None, **options):
        return App(self.store, Tutor(self.store, provider, judge=judge), **options)


class Server(Base):
    def test_tokens_cannot_be_forged_or_crossed(self):
        app = self.app(Says("hi"))
        ada = self.store.enroll("Ada")
        self.assertEqual(app.student_for(app.student_token(ada.id)).id, ada.id)
        for bad in (f"{ada.id}.{'0' * 32}", app.teacher_token, "", ada.id):
            with self.assertRaises(ApiError):
                app.student_for(bad)
        with self.assertRaises(ApiError):
            app.require_teacher(app.student_token(ada.id))

    def test_sealed_code_never_reaches_the_browser_until_earned(self):
        app = self.app(Says(RECURSIVE))
        ada = self.store.enroll("Ada", ["conditionals", "loops", "functions"])
        app.chat(ada, {"text": "write factorial"}, lambda event: None)
        state = app.state(ada)
        self.assertNotIn("factorial(n - 1)", json.dumps(state))
        seal = state["chat"][-1]["seals"][0]
        self.assertFalse(app.unseal(ada, {"id": seal["id"]})["ok"])
        ada.grant("recursion", {"how": "proof"})
        self.assertIn("factorial(n - 1)", app.unseal(ada, {"id": seal["id"]})["original"])

    def test_receipts_notice_editing(self):
        app = self.app(Says("Try it yourself first."))
        ada = self.store.enroll("Ada")
        app.chat(ada, {"text": "hello"}, lambda event: None)
        receipt = app.receipt(ada)
        self.assertEqual(app.verify({"receipt": receipt})["problems"], [])
        receipt["events"].pop(1)
        self.assertTrue(app.verify({"receipt": receipt})["problems"])


class SecondReader(Base):
    def test_holds_a_walkthrough_and_opens_it_with_the_right_skill(self):
        reader = Reader(("Recursion", "dictates the steps"))
        app = self.app(Says(PROSE), judge=reader)
        ada = self.store.enroll("Ada", ["conditionals", "loops", "functions"])
        app.chat(ada, {"text": "how"}, lambda event: None)
        state = app.state(ada)
        self.assertNotIn("minus one", json.dumps(state))
        seal = state["chat"][-1]["seals"][0]
        self.assertEqual(seal["concepts"], ["recursion"])
        ada.grant("recursion", {"how": "proof"})
        self.assertIn("minus one", app.unseal(ada, {"id": seal["id"]})["original"])

    def test_sees_what_was_already_shown_but_not_what_the_student_typed(self):
        reader = Reader()
        app = self.app(Says("First, write the line def factorial(n): yourself.", "Now think about one."),
                       judge=reader)
        ada = self.store.enroll("Ada")
        app.chat(ada, {"text": "SECRET ORDERS"}, lambda event: None)
        app.chat(ada, {"text": "next"}, lambda event: None)
        self.assertIn("def factorial", reader.seen[-1]["earlier"][0])
        self.assertNotIn("SECRET", json.dumps(reader.seen))


class Study(Base):
    def test_arms_stay_balanced_and_the_open_arm_is_not_gated(self):
        app = self.app(Says(RECURSIVE), study=True)
        for number in range(6):
            app.join({"name": f"Person {number}"})
        arms = [s.state["arm"] for s in self.store.all()]
        self.assertEqual((arms.count("open"), arms.count("earned")), (3, 3))
        for student in self.store.all():
            app.chat(student, {"text": "write factorial"}, lambda event: None)
            visible = "factorial(n - 1)" in json.dumps(app.state(student))
            self.assertEqual(visible, student.state["arm"] == "open")

    def test_export_carries_no_names_or_typed_text(self):
        app = self.app(Says("Try it yourself first."))
        app.join({"name": "Grace Hopper"})
        app.chat(self.store.all()[0], {"text": "my private words"}, lambda event: None)
        out = Path(self.folder.name) / "out"
        self.assertEqual(export(self.store, out), 1)
        text = (out / "students.csv").read_text() + (out / "events.jsonl").read_text()
        for forbidden in ("grace", "hopper", "Grace", "private words"):
            self.assertNotIn(forbidden, text)
        row = next(csv.DictReader((out / "students.csv").read_text().splitlines()))
        self.assertEqual((row["messages"], row["record_intact"]), ("1", "True"))


if __name__ == "__main__":
    unittest.main()
