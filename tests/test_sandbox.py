"""Student code must not be able to reach the server or cheat its own grading."""

import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path

from earned.course import load_course
from earned.proofs.sandbox import run_job, run_tests
from earned.proofs.verify import check_submission

LINUX = sys.platform.startswith("linux")


def run(code):
    return run_job({"mode": "run", "code": code})


class Escapes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.secret = Path(self.folder.name) / "secret.key"
        self.secret.write_text("TOPSECRET123")

    def test_cannot_read_files_by_walking_out_of_the_library_folder(self):
        path = sysconfig.get_path("stdlib") + "/" + "../" * 20 + str(self.secret).lstrip("/")
        for code in (f"import random\nfd = random._os.open({path!r}, 0)\nprint(random._os.read(fd, 99))",
                     f"import random\nio = random._os.sys.modules['io']\nprint(io.FileIO({str(self.secret)!r}).read())",
                     f"print(open({str(self.secret)!r}).read())"):
            reply = run(code)
            self.assertFalse(reply["ok"], code)
            self.assertNotIn("TOPSECRET", str(reply))

    def test_cannot_start_a_process_or_load_more_of_the_interpreter(self):
        marker = Path(self.folder.name) / "spawned"
        for code in (f"import random\nrandom._os.system('touch {marker}')",
                     "import random\nimp = random._os.sys.modules['_imp']\nimp.create_builtin",
                     "import random\nrandom._os.sys.modules['builtins'].__import__('_posixsubprocess')",
                     "import random\nrandom._os.fork()"):
            self.assertFalse(run(code)["ok"], code)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(LINUX, "kernel filter is Linux only")
    def test_the_kernel_refuses_even_when_python_guards_are_gone(self):
        import subprocess

        child = Path(__file__).resolve().parents[1] / "src/earned/proofs/sandbox_child.py"
        probe = (f"import importlib.util, os, socket, subprocess\n"
                 f"spec = importlib.util.spec_from_file_location('c', {str(child)!r})\n"
                 f"c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)\n"
                 f"assert c.seal_off()\n"
                 f"for name, action in [('open', lambda: os.open({str(self.secret)!r}, 0)), ('socket', socket.socket),\n"
                 f"                     ('fork', os.fork), ('kill', lambda: os.kill(os.getppid(), 0))]:\n"
                 f"    try:\n        action(); print('ALLOWED', name)\n"
                 f"    except OSError:\n        print('refused', name)\n")
        out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True).stdout
        self.assertEqual(out.split(), ["refused", "open", "refused", "socket", "refused", "fork", "refused", "kill"])

    def test_expected_answers_are_not_in_the_child(self):
        spy = ("def f(x):\n    try:\n        raise ValueError\n    except ValueError as e:\n"
               "        return str(e.__traceback__.tb_frame.f_back.f_locals.get('job'))\n")
        reply = run_tests(spy, "f", [[[1], "HIDDEN-ANSWER"]])
        self.assertNotIn("HIDDEN-ANSWER", str(reply))

    def test_proofs_refuse_code_that_reaches_into_the_grader(self):
        challenge = load_course("intro-python").challenge("power")
        for code in ("def power(b, e):\n    return ().__class__\n",
                     "import sys\ndef power(b, e):\n    return 1\n",
                     "def power(b, e):\n    return getattr(b, 'real')\n"):
            report = check_submission(code, challenge)
            self.assertEqual([c.id for c in report.checks], ["safe"], code)


class OrdinaryCode(unittest.TestCase):
    def test_what_students_actually_write_still_runs(self):
        code = ("import math, random, collections, dataclasses, statistics, functools\n"
                "@dataclasses.dataclass\nclass P:\n    x: int = 1\n"
                "@functools.lru_cache\ndef fib(n):\n    return n if n < 2 else fib(n-1) + fib(n-2)\n"
                "random.seed(1)\n"
                "print(fib(30), math.sqrt(16), P(), collections.Counter('aab')['a'], statistics.mean([1, 2, 3]))\n"
                "try:\n    {}['x']\nexcept KeyError as error:\n    print('caught', error)\n"
                "print([n * n for n in range(4)], f'{random.randint(1, 1)}')\n")
        reply = run(code)
        self.assertTrue(reply["ok"], reply)
        self.assertIn("832040 4.0 P(x=1) 2 2", reply["output"])
        self.assertIn("caught 'x'", reply["output"])

    def test_errors_are_still_readable(self):
        reply = run("x = [1]\nprint(x[5])\n")
        self.assertEqual(reply["error"], "IndexError: list index out of range (line 2)")


if __name__ == "__main__":
    unittest.main()
