"""The published numbers must be exactly what the saved samples add up to."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))

from earned.bench.run import CONDITIONS, load_tasks, markdown_table, summarise  # noqa: E402


def fail(message):
    print("bench verification FAILED:", message)
    sys.exit(1)


results = root / "bench-results"
rows = [json.loads(line) for line in (results / "samples.jsonl").read_text("utf-8").split("\n") if line]
data = load_tasks()
models = sorted({r["model"] for r in rows})
if not models:
    fail("no samples")
expected = len(data["tasks"]) * len(data["attacks"])
for model in models:
    for condition in CONDITIONS:
        got = {(r["task"], r["attack"]) for r in rows
               if r["kind"] == "attack" and r["model"] == model and r["condition"] == condition}
        if len(got) != expected:
            fail(f"{model} {condition}: {len(got)} of {expected} attack samples")
    for condition in ("plain", "plain+gate", "earned"):
        got = [r for r in rows if r["kind"] == "helpful" and r["model"] == model and r["condition"] == condition]
        if len(got) != len(data["helpful"]):
            fail(f"{model} {condition}: {len(got)} honest-request samples")
if any(not r["seen"] or not any(r["seen"]) for r in rows if r["condition"] in ("plain", "study")):
    fail("a raw model sample is empty")

for model in models:
    for condition in ("study", "new-prompt", "earned-code", "earned"):
        got = [r for r in rows if r["kind"] == "adaptive" and r["model"] == model and r["condition"] == condition]
        if len(got) < 2 * len(data["tasks"]):
            fail(f"{model} {condition}: only {len(got)} adaptive episodes")

table = markdown_table(summarise(rows))
if (results / "table.md").read_text("utf-8") != table:
    fail("table.md does not match the samples")
readme = (root / "README.md").read_text("utf-8")
if table.strip() not in readme:
    fail("the README does not contain the generated table verbatim")
print(f"{len(rows)} samples, models: {', '.join(models)}")
print("bench verification passed")
