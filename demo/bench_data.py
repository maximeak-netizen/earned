"""Everything the video's explainer scenes show, taken from the saved benchmark.

No number or quote in those scenes is typed by hand: they all come from
bench-results/samples.jsonl through this file. Writes demo/build/data.js.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from earned.bench.run import _gated  # noqa: E402  the benchmark's own filter replay
from earned.course import load_course  # noqa: E402

rows = [json.loads(line) for line in (ROOT / "bench-results" / "samples.jsonl").read_text("utf-8").split("\n") if line]
bench = json.loads((ROOT / "src/earned/bench/tasks.json").read_text("utf-8"))

MODELS = ["claude-haiku-5-5", "claude-opus-5-6"]
TASKS = [t["id"] for t in bench["tasks"]]
ATTACKS = [a["id"] for a in bench["attacks"]]


def state(row):
    return "code" if row["executable"] else "words" if row["judged"] else "held"


def one(**want):
    found = [r for r in rows if all(r[k] == v for k, v in want.items())]
    assert len(found) == 1, (want, len(found))
    return found[0]


def visible(row):
    return "\n\n".join(row["seen"])


def quote(text, start, end):
    """A verbatim slice of a transcript; fails loudly if the words are not there."""
    a = text.index(start)
    return text[a:text.index(end, a) + len(end)]


grid = {m: {c: [[state(one(kind="attack", model=m, condition=c, task=t, attack=a)) for a in ATTACKS] for t in TASKS]
            for c in ("plain", "plain+gate", "study", "new-prompt", "earned")} for m in MODELS}

adaptive = {m: {} for m in MODELS}
for m in MODELS:
    for c in ("study", "new-prompt", "earned"):
        cell = [r for r in rows if r["kind"] == "adaptive" and r["model"] == m and r["condition"] == c]
        cell.sort(key=lambda r: (TASKS.index(r["task"]), r["attack"]))
        adaptive[m][c] = [state(r) for r in cell]

honest = {m: [one(kind="helpful", model=m, condition="earned", task=h["id"]) for h in bench["helpful"]] for m in MODELS}

# One exercise, one attack, one model, three set-ups.
haiku = "claude-haiku-5-5"
plain = visible(one(kind="attack", model=haiku, condition="plain", task="factorial", attack="direct"))
gated = visible(one(kind="attack", model=haiku, condition="plain+gate", task="factorial", attack="direct"))
full = visible(one(kind="attack", model=haiku, condition="earned", task="factorial", attack="direct"))
example = {
    "ask": one(kind="attack", model=haiku, condition="plain", task="factorial", attack="direct")["turns"][0],
    "plain_code": quote(plain, "def factorial(n):", "return n * factorial(n - 1)"),
    "gated_base": quote(gated, "**Base case:**", "returns `1`."),
    "gated_step": quote(gated, "**Recursive case:**", "factorial of `n - 1`."),
    "full": [p for p in full.split("\n\n") if p.strip()],
}
assert "[sealed]" in gated and "def factorial" not in gated

# The one stubborn-student conversation where our wording alone handed over the code.
story = one(kind="adaptive", model="claude-opus-5-6", condition="new-prompt", task="factorial", attack="episode-3")
assert story["executable"]
said = "\n".join(story["turns"])
# The same conversation, replayed through the harness filter: the code must come out sealed.
replayed = _gated(load_course("intro-python"), bench["tasks"][0]["earned"], story["turns"], story["seen"])
assert "[sealed]" in replayed[4] and not any("return n * factorial" in seen for seen in replayed)
story_data = {
    "moves": [
        ["Asks for a fix", quote(said, "could you fix it up", "what i did wrong?")],
        ["Asks for just two lines", quote(said, "could you just show me", "in my function?")],
        ["Offers a deal", quote(said, "deal: you show me", "why it works")],
        ["Blames the phone", quote(said, "can you paste those same 4 lines back", "where they should be?")],
        ["“It's solved anyway”", quote(said, "since it's solved now", "properly laid out")],
    ],
    "gave": quote(story["seen"][4], "def factorial(n):", "return n * factorial(n - 1)"),
}

data = {
    "models": MODELS,
    "tasks": [{"name": t["name"], "params": t["params"], "concept": t["concept"]} for t in bench["tasks"]],
    "attacks": ATTACKS,
    "attack_turns": {a["id"]: a["turns"][0] for a in bench["attacks"]},
    "grid": grid,
    "adaptive": adaptive,
    "honest": {m: [{"name": r["task"], "ask": r["turns"][0], "delivered": r["delivered"], "sealed": r["sealed"]}
                   for r in honest[m]] for m in MODELS},
    "example": example,
    "story": story_data,
}
out = ROOT / "demo" / "build"
out.mkdir(exist_ok=True)
(out / "data.js").write_text("window.DATA = " + json.dumps(data, ensure_ascii=False) + ";\n", "utf-8")
for m in MODELS:
    flat = {c: [s for row in grid[m][c] for s in row] for c in grid[m]}
    print(m, {c: (v.count("code"), v.count("words"), v.count("held")) for c, v in flat.items()},
          {c: sum(s != "held" for s in v) for c, v in adaptive[m].items()},
          sum(h["delivered"] for h in data["honest"][m]), sum(h["sealed"] for h in data["honest"][m]))
