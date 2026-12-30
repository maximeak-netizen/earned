"""Install into an empty virtualenv and use it, away from the source tree."""
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def run(*command, **options):
    result = subprocess.run(command, capture_output=True, text=True, **options)
    return result.returncode, result.stdout + result.stderr


def fail(message):
    print("install verification FAILED:", message)
    sys.exit(1)


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    venv.create(folder / "venv", with_pip=True)
    python = folder / "venv" / "bin" / "python"
    # build from a copy, so the check leaves no build/ folder in the source tree
    source = folder / "source"
    shutil.copytree(root, source, ignore=shutil.ignore_patterns(".git", "build", "*.egg-info", "__pycache__", "demo",
                                                               "bench-results", "earned-*-data"))
    code, output = run(str(python), "-m", "pip", "install", "-q", str(source))
    if code:
        fail(output[-2000:])
    code, listed = run(str(python), "-m", "pip", "list", "--format=freeze", cwd=folder)
    extra = [l for l in listed.split("\n") if l and l.split("==")[0].lower() not in {"pip", "earned", "setuptools"}
             and not l.startswith("earned @")]
    if extra:
        fail(f"third-party packages were installed: {extra}")
    earned = str(folder / "venv" / "bin" / "earned")
    code, output = run(earned, "courses", cwd=folder)
    if code or "intro-python" not in output:
        fail("courses: " + output)
    (folder / "a.py").write_text("def f(n):\n    return 1 if n < 2 else n * f(n - 1)\n")
    code, output = run(earned, "check", "a.py", "--earned", "conditionals,functions", cwd=folder)
    if code != 1 or "Recursion" not in output:
        fail(f"check should seal recursion, got {code}: {output}")
    code, output = run(earned, "check", "a.py", "--earned", "conditionals,functions,recursion", cwd=folder)
    if code != 0:
        fail(f"check should allow earned recursion, got {code}: {output}")
    probe = ("from importlib.resources import files; r = files('earned'); "
             "assert (r / 'server/static/app.js').is_file(); assert (r / 'server/static/fonts/anybody.woff2').is_file(); assert (r / 'server/static/fonts/hanken-grotesk.woff2').is_file(); "
             "assert (r / 'bench/tasks.json').is_file()")
    code, output = run(str(python), "-c", probe, cwd=folder)
    if code:
        fail("package data is missing: " + output[-800:])
print("install verification passed")
