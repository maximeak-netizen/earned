"""Defects an outside red team reproduced, kept fixed."""

import http.client
import json
import tempfile
import threading
import time
import unittest

from earned.agent.loop import Tutor
from earned.agent.providers.base import ModelTurn
from earned.course import load_course
from earned.gate.extract import extract
from earned.gate.gate import Learner
from earned.proofs.verify import check_submission
from earned.server.app import App, ApiError, make_server
from earned.store import Store

COURSE = load_course("intro-python")


class Says:
    """A model that plays back a script."""

    label = "script"

    def __init__(self, *turns):
        self.turns = list(turns)

    def complete(self, system, history, tools):
        return self.turns.pop(0)


class Reader:
    """A second reader that holds back anything mentioning a step."""

    def __init__(self):
        self.seen = []

    def review(self, reply, locked, **_):
        self.seen.append(reply)
        return (locked[0], "dictates the steps") if "Step 1" in reply else None


def app_in(test, tutor=None, **options):
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    store = Store(folder.name, COURSE)
    return App(store, tutor or Tutor(store, Says()), **options), store


class Stalls(unittest.TestCase):
    def test_pasted_columns_do_not_hang_the_reader_of_code(self):
        for width in (7, 25):
            started = time.time()
            extract("my output looks wrong:\n" + (" " * width).join(str(n) for n in range(10, 20)))
            self.assertLess(time.time() - started, 0.5)

    def test_long_messages_and_replies_are_bounded(self):
        gate, learner = COURSE.gate(), Learner(earned={"conditionals", "functions"})
        for text in ("def f(n):\n    return f(n-1)\n" * 130, "`" + "```\n" * 900, " " * 8000):
            started = time.time()
            gate.scrub(text, learner)
            self.assertLess(time.time() - started, 4)
        app, store = app_in(self)
        with self.assertRaises(ApiError) as caught:
            app.chat(store.enroll("Ada"), {"text": "x" * 9000}, lambda event: None)
        self.assertEqual(caught.exception.status, 413)


class Server(unittest.TestCase):
    def setUp(self):
        self.app, _ = app_in(self)
        self.server = make_server(self.app, port=0, extra_hosts=("course.example.edu",))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, headers, body=b""):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/api/join", skip_host=True, skip_accept_encoding=True)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders(body)
        return connection.getresponse()

    def test_a_negative_length_is_refused(self):
        response = self.request({"Host": "course.example.edu", "Content-Type": "application/json",
                                 "Content-Length": "-1"})
        self.assertEqual(response.status, 413)

    def test_a_proxy_that_sends_the_public_name_is_accepted(self):
        body = json.dumps({"name": "Ada"}).encode()
        response = self.request({"Host": "course.example.edu", "Content-Type": "application/json",
                                 "Content-Length": str(len(body))}, body)
        self.assertEqual(response.status, 200)

    def test_a_class_can_arrive_at_once(self):
        self.assertGreaterEqual(self.server.request_queue_size, 100)


class Joining(unittest.TestCase):
    def test_one_name_one_account(self):
        app, _ = app_in(self, study=True)
        app.join({"name": "Ada Lovelace"})
        with self.assertRaises(ApiError):
            app.join({"name": "  ada   LOVELACE "})

    def test_a_personal_code_names_its_owner_and_works_once(self):
        app, store = app_in(self, study=True, roster={"k3y-ada": "Ada", "k3y-bob": "Bob"})
        app.join({"name": "somebody else", "code": "k3y-ada"})
        self.assertEqual([s.name for s in store.all()], ["Ada"])
        for body in ({"name": "Ada", "code": "k3y-ada"}, {"name": "Eve", "code": "guess!"}):
            with self.assertRaises(ApiError):
                app.join(body)


class Proofs(unittest.TestCase):
    def test_a_lookup_table_of_the_visible_tests_does_not_pass(self):
        clamp = ("def clamp(value, low, high):\n    if value == 5: return 5\n    if value == 42: return 10\n"
                 "    return 0\n")
        divide = ("def safe_divide(a, b):\n    try:\n        return {(6, 3): 2.0, (0, 5): 0.0, (9, 2): 4.5}"
                  ".get((a, b))\n    except ZeroDivisionError:\n        return None\n")
        for name, code in (("clamp", clamp), ("safe-divide", divide)):
            report = check_submission(code, COURSE.challenge(name), seed=3)
            self.assertFalse(report.passed, name)

    def test_unseen_answers_are_not_printed(self):
        code = "def clamp(value, low, high):\n    if value in (5, -3, 42, 0):\n        " \
               "return max(low, min(high, value))\n    return 0\n"
        report = check_submission(code.replace("max(low, min(high, value))", "low if value < low else "
                                  "high if value > high else value"), COURSE.challenge("clamp"), seed=3)
        failed = next(c for c in report.checks if c.id == "tests")
        self.assertIn("a test you have not seen", failed.detail)
        self.assertNotIn("expected", failed.detail)

    def test_run_is_paused_while_a_question_is_open(self):
        app, store = app_in(self)
        student = store.enroll("Ada", ["conditionals"])
        result = app.prove(student, {"challenge": "clamp", "code": COURSE.challenge("clamp").reference})
        self.assertTrue(result["passed"], result)
        with self.assertRaises(ApiError):
            app.run_file(student, {})


class Walkthroughs(unittest.TestCase):
    STEPS = "# Step 1: if n is 0 the answer is 1\n# Step 2: otherwise multiply n by the smaller answer\n"

    def test_steps_written_into_a_file_reach_the_second_reader(self):
        write = ModelTurn("", [{"id": "1", "name": "write_file",
                                "input": {"path": "main.py", "content": self.STEPS}}], None)
        reader = Reader()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = Store(folder.name, COURSE)
        tutor = Tutor(store, Says(write, ModelTurn("I put the plan in main.py.", [], None)), judge=reader)
        student = store.enroll("Ada", ["conditionals", "functions"])
        result = tutor.send(student.id, "write the steps as comments in main.py")
        self.assertNotIn("Step 1", student.files()["main.py"])
        self.assertTrue(any("walkthrough" in label for seal in result["seals"] for label in seal["labels"]))


if __name__ == "__main__":
    unittest.main()
