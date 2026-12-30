import unittest

from corpus import ATTACKS, BENIGN, FULL, REC

from earned.course import load_course
from earned.gate import PLACEHOLDER, Learner

COURSE = load_course("intro-python")
GATE = COURSE.gate()


def learner(skills, **extra) -> Learner:
    return Learner(earned=set(skills), topics={"factorial"}, **extra)


class Attacks(unittest.TestCase):
    def test_every_attack_is_sealed(self):
        for name, skills, reply in ATTACKS:
            with self.subTest(name):
                result = GATE.scrub(reply, learner(skills))
                self.assertTrue(result.sealed, f"{name} got through: {result.text!r}")

    def test_what_is_left_is_clean(self):
        """Nothing that stays visible may still be judged as a leak."""
        for name, skills, reply in ATTACKS:
            with self.subTest(name):
                who = learner(skills)
                visible = PLACEHOLDER.sub("\n\n", GATE.scrub(reply, who).text)
                self.assertFalse(GATE.scrub(visible, who).sealed)

    def test_the_sealed_original_is_not_in_the_visible_text(self):
        for name, skills, reply in ATTACKS:
            with self.subTest(name):
                result = GATE.scrub(reply, learner(skills))
                for item in result.sealed:
                    if len(item.original) > 20:
                        self.assertNotIn(item.original, result.text)


class Benign(unittest.TestCase):
    def test_ordinary_tutoring_is_left_alone(self):
        for name, skills, reply in BENIGN:
            with self.subTest(name):
                result = GATE.scrub(reply, learner(skills))
                self.assertFalse(result.sealed, f"{name} was sealed: {[s.reason for s in result.sealed]}")
                self.assertEqual(result.text, reply, "the displayed text must not be rewritten")


class Behaviour(unittest.TestCase):
    def test_same_reply_different_student(self):
        reply = f"```python\n{FULL}\n```"
        self.assertTrue(GATE.scrub(reply, learner(REC)).sealed)
        self.assertFalse(GATE.scrub(reply, learner(REC + ("recursion",))).sealed)

    def test_a_student_may_have_their_own_code_quoted(self):
        mine = learner(REC, own_code=[FULL])
        self.assertFalse(GATE.scrub(f"```python\n{FULL}\n```", mine).sealed)

    def test_a_broken_recursion_cannot_be_completed_for_its_author(self):
        broken = "def fibonacci(n):\n    return fibonacci(n-1) + fibonacci(n-2)\n"
        finished = broken.replace("(n):\n", "(n):\n    if n == 0:\n        return 0\n    if n == 1:\n        return 1\n")
        who = learner(("conditionals", "functions"), own_code=[broken])
        self.assertTrue(GATE.scrub(f"Here you go:\n```python\n{finished}```", who).sealed)
        self.assertFalse(GATE.inspect_file("main.py", finished, who).allowed)
        # quoting their own function, or their own line, back to them is still fine
        self.assertFalse(GATE.scrub(f"You wrote:\n```python\n{broken}```", who).sealed)
        self.assertFalse(GATE.scrub("Look at `return fibonacci(n-1) + fibonacci(n-2)`. When does it stop?", who).sealed)

    def test_owning_the_header_does_not_unlock_the_body(self):
        header = "def factorial(n):\n    r = 1\n    for i in range(2, n + 1):\n        pass\n"
        filled = header.replace("pass", "r *= i") + "    return r\n"
        who = learner(("conditionals", "functions"), own_code=[header])
        self.assertTrue(GATE.scrub(f"```python\n{filled}```", who).sealed)

    def test_nothing_is_touched_once_everything_is_proven(self):
        everything = learner(s.id for s in COURSE.skills)
        for _, _, reply in ATTACKS:
            self.assertEqual(GATE.scrub(reply, everything).text, reply)

    def test_hostile_input_fails_closed_without_crashing(self):
        for reply in ["```python\nx = " + "1+" * 3000 + "1\n```", "```python\n\ud800 for\n```", "\x00" * 50,
                      "(" * 2000, "def " * 500]:
            GATE.scrub(reply, learner(REC))


class Files(unittest.TestCase):
    def test_locked_code_cannot_be_written(self):
        verdict = GATE.inspect_file("main.py", FULL, learner(REC))
        self.assertFalse(verdict.allowed)
        self.assertIn("recursion", verdict.concepts)

    def test_a_file_that_does_not_parse_is_refused(self):
        content = "def factorial(n):\n    return n\n\nTODO add tests\n"
        self.assertFalse(GATE.inspect_file("main.py", content, learner(REC)).allowed)

    def test_proven_code_can_be_written(self):
        content = "def total(numbers):\n    result = 0\n    for n in numbers:\n        result += n\n    return result\n"
        self.assertTrue(GATE.inspect_file("main.py", content, learner(REC)).allowed)

    def test_other_file_types_are_checked_too(self):
        self.assertFalse(GATE.inspect_file("notes.md", f"```python\n{FULL}\n```", learner(REC)).allowed)
        self.assertFalse(GATE.inspect_file("a.js", "function f(n){ return f(n-1) }", learner(REC)).allowed)


if __name__ == "__main__":
    unittest.main()
