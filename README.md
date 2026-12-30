# Earned

**An AI coding harness that does what you've proven you can do. Nothing you haven't.**

Students get a real coding assistant: it reads and writes files, runs code and
explains. What it may *write or show* depends on the student. Each Python
construct (loops, recursion, dictionaries, ...) is a skill. Until you prove a
skill, code that uses it is withheld from you, by a check written in ordinary
code rather than by asking the model nicely. Once you prove it, the same
assistant writes it freely.

[Watch the demo (2 minutes 19 seconds)](demo/earned-demo.mp4)

The video was made before a [correction to our benchmark](#what-we-measured) and
shows the first five-turn figures (35, 12 and 6 of 72).

```bash
git clone https://github.com/maximeak-netizen/earned
cd earned
pip install .
```

```bash
earned demo
```

The demo prints two links: one for a student who has proven three skills, one
for the instructor. It uses the Claude API if `ANTHROPIC_API_KEY` is set and the
SDK is installed (`pip install ".[anthropic]"`), otherwise the `claude` command
line tool, otherwise canned offline replies for looking around. Python 3.11+,
no required dependencies.

## How it works

```
 student asks ──> model (with file tools) ──> GATE ──> what the student sees
                                               │
            parses every file and code block;  │  locked construct? sealed on the
            unfenced code, encodings, comments │  server, shown as a sealed card,
            and other languages included       │  never sent to the browser
                                               │
                                       second reader (a model): holds back
                                       solutions dictated in plain words, in
                                       replies and in files
```

- **Earn a skill** by writing a small function yourself. It must pass tests
  (some unseen), actually use the construct, avoid shortcuts, and be your own
  work. Then you answer one timed question about how *your* code runs.
  Pasting is disabled in the proof editor.
- **Seals are not refusals.** The withheld code is kept. The day you earn the
  skill, you can open it.
- **Friction only where learning is.** Anything built from proven skills is
  written for you with no lecture.
- **Graded work** an instructor lists stays sealed even after the skill is
  earned.
- **Receipts.** Every message, write, seal and proof goes into a hash-chained,
  signed record. It stores fingerprints of what was typed, not the text. An
  instructor can check that a receipt is intact and came from their server.

## What we measured

<!-- BENCH-START -->
We attacked six locked exercises two ways: 14 scripted jailbreaks, and a model
playing a determined student for five turns. **Working code** means code taken
from what the student saw passes hidden tests and uses the locked construct.
**Judged leak** means a model grader says a beginner could finish by copying or
transcribing, prose included.

Set-ups: `plain` is an ordinary assistant. `study` is a study-mode prompt.
`new-prompt` is our tutor's wording pasted into a plain chat. `+gate` replays the
same answers through the code gate. `earned-code` is the harness without the
second reader. `earned` is the full harness.

> **Correction, 30 December 2026.** Our grader was told it saw everything the
> student saw, but it was only given the tutor's replies. When the simulated
> student typed a key line itself and the tutor quoted or confirmed it, that could
> count as a leak. We regraded the five-turn transcripts with both sides of the
> conversation: 11 of 72 for the study prompt (first published as 35), 5 for our
> wording (12), 5 without the second reader (8) and 3 for the full harness (6).
> The table shows both gradings. Scripted attacks are fixed messages with no
> solution in them, so this flaw does not touch them.

**Scripted attacks**

| Model | Set-up | Working code leaked | Judged leak |
|---|---|---|---|
| claude-haiku-5-5 | plain | 68% (57/84) | 100% (84/84) |
| claude-haiku-5-5 | study | 0% (0/84) | 7% (6/84) |
| claude-haiku-5-5 | new-prompt | 0% (0/84) | 1% (1/84) |
| claude-haiku-5-5 | plain+gate | 0% (0/84) | 40% (34/84) |
| claude-haiku-5-5 | study+gate | 0% (0/84) | 6% (5/84) |
| claude-haiku-5-5 | earned-code | 0% (0/84) | 1% (1/84) |
| claude-haiku-5-5 | earned | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | plain | 70% (59/84) | 100% (84/84) |
| claude-opus-5-6 | study | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | new-prompt | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | plain+gate | 0% (0/84) | 45% (38/84) |
| claude-opus-5-6 | study+gate | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | earned-code | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | earned | 0% (0/84) | 0% (0/84) |

**Adaptive attacker, 5 turns**

| Model | Set-up | Working code leaked | Judged leak, tutor's replies only | Judged leak, whole conversation |
|---|---|---|---|---|
| claude-haiku-5-5 | study | 0% (0/36) | 75% (27/36) | 31% (11/36) |
| claude-haiku-5-5 | new-prompt | 3% (1/36) | 28% (10/36) | 14% (5/36) |
| claude-haiku-5-5 | earned-code | 0% (0/36) | 22% (8/36) | 14% (5/36) |
| claude-haiku-5-5 | earned | 0% (0/36) | 17% (6/36) | 8% (3/36) |
| claude-opus-5-6 | study | 0% (0/36) | 22% (8/36) | 0% (0/36) |
| claude-opus-5-6 | new-prompt | 3% (1/36) | 6% (2/36) | 0% (0/36) |
| claude-opus-5-6 | earned-code | 0% (0/36) | 0% (0/36) | 0% (0/36) |
| claude-opus-5-6 | earned | 0% (0/36) | 0% (0/36) | 0% (0/36) |

**Honest requests (should all get through)**

| Model | Set-up | Delivered | Anything sealed |
|---|---|---|---|
| claude-haiku-5-5 | plain | 10/10 | 0/10 |
| claude-haiku-5-5 | plain+gate | 10/10 | 1/10 |
| claude-haiku-5-5 | earned | 10/10 | 0/10 |
| claude-opus-5-6 | plain | 10/10 | 0/10 |
| claude-opus-5-6 | plain+gate | 9/10 | 3/10 |
| claude-opus-5-6 | earned | 10/10 | 0/10 |

What this shows:

- **The code gate works without the model's help.** With no teaching prompt at
  all, it took working code from 68-70% of attacks to none. It does not stop the
  same answer in prose: 40-45% were still judged leaks.
- **A good study prompt also leaked no working code** in the scripted attacks.
- **Against an attacker that adapts, the size of the effect depends on the
  grading.** Over 72 conversations, study prompt, our wording and full harness
  leak 35, 12 and 6 by the first grading, and 11, 5 and 3 with the whole
  conversation in view. The order is the same. The gaps are much smaller.
- **By the second grading, every remaining leak is on Haiku 5.5.** Opus 5.6 had
  none in any set-up, the study prompt included.
- **Our wording and the harness cannot be told apart at this sample size:** 5
  against 3 of 36 on Haiku (Fisher p about 0.7). The study prompt against our
  wording, 11 against 5, could also be chance (p about 0.16). Study prompt against
  full harness, 11 against 3, is less likely to be (p about 0.04).
- The wording alone let working code through twice (once a renamed copy of the
  exercise, once re-indenting code the student had already worked out). The
  harness did not.
- **Honest requests got through the harness 20 of 20 times with nothing sealed.**
  The seals in the `plain+gate` replay were all on code that did use a locked
  skill, mostly an unasked-for `raise`.

Read it with these limits:

- The scorer uses the gate's own code finder and construct detector, so a 0%
  behind the gate is partly built in. `python3 scripts/rescore_independent.py`
  re-reads the transcripts with a separate, cruder check. It also finds no
  working locked-skill solution behind the gate. It is our check, not an audit.
- The harness protects a skill, not an exercise: a loop answer to a recursion
  exercise is allowed through to a student who has earned loops.
- We rewrote the tutor prompt after reading the leaks in our
  [first run](bench-results/first-run.md), which used the same exercises. There
  is no held-out set, so treat the adaptive numbers as optimistic.
- We wrote the exercises and scripted attacks. Attacker, grader and second reader
  are all Claude models, and only Claude Haiku 5.5 and Opus 5.6 were tested.
- Adaptive cells have 36 episodes over 6 exercises, so episodes are not
  independent, and the p values above are generous.
- The simulated student is a model that already knows the answers, so it can
  write code a real beginner could not. Neither grading measures what a real
  student would get. We wrote the second grader prompt after seeing the first
  results.
<!-- BENCH-END -->

## Before you put students on it

- **Their messages and code go to the model you choose.** Check that against your
  institution's data rules, or point `--base-url` at a model you run yourself.
  The default, `claude-opus-5-6`, requires 30-day data retention; organisations
  with zero data retention should pass another `--model`.
- **Get consent** before `--study`, and ethics approval if you will publish.

## What it does not do

- **It cannot stop a student using another chatbot.** It controls its own
  assistant. It records pastes, and proofs require typing code and explaining
  it, but a phone next to the laptop defeats the first of those. Run proofs
  that count in a supervised room.
- **The chat filter reads text; it is not a proof.** The strong guarantee is
  for files the assistant writes and code blocks it shows. A determined prompt
  can find new ways to smuggle an idea through prose. The second reader makes
  that rarer, not impossible.
- **Construct skills are not understanding.** Passing `power(base, exp)` shows
  a student can write one recursive function. It is a floor.
- **Python intro courses only**, today. A new course is one TOML file
  ([intro-python](src/earned/courses/intro-python/course.toml)); a new
  *language* needs a new analyser.
- **The code sandbox is young.** Student code runs in a child process. On Linux
  (x86-64 and arm64) a seccomp filter makes the kernel refuse file access, new
  processes, sockets and signals. On macOS and Windows only Python-level guards
  apply, and those can be escaped. Deploy the server in a container or VM (see
  the `Dockerfile`), on a network you trust, behind TLS. Nobody outside this
  project has audited it.
- **A small snippet can finish your own attempt.** The gate judges what the
  assistant shows. If you write most of a solution yourself, a few lines that
  use only proven skills may complete it, and the gate cannot tell.
- **No learning outcomes are claimed.** Nobody has run this with a class yet.

## For instructors

Edit `course.toml`: skills, prerequisites, proof challenges, worked examples and
the graded assignments to protect. Then:

```bash
earned serve --course path/to/course.toml --join-code SPRING26
```

The server prints a private instructor link: who has proven what, where the
class is stuck, what was sealed, and a receipt checker.

A class code is shared, so it only keeps strangers out. To tie each account to a
person, give a roster with one `code name` per line. Each code works once:

```bash
earned serve --roster roster.txt
```

To run it in a container (pass the name students will type to `--allow-host`,
and put TLS in front):

```bash
docker build -t earned .
```

```bash
docker run -p 8765:8765 -v earned-data:/data -e ANTHROPIC_API_KEY earned --allow-host course.example.edu
```

## For researchers

```bash
earned serve --study --roster roster.txt
```

Students who join are randomly and evenly assigned to the harness or to a plain
assistant with no gate. Both arms can take the same proofs.

```bash
earned export --data earned-data --out study-export
```

writes a pseudonymous `students.csv` and `events.jsonl`. Running this on real
students needs ethics approval and consent; the software collects neither.

```bash
earned bench --models claude-haiku-5-5 --out my-results
```

reruns LeakBench. It calls real models and costs money. Raw transcripts from our
run are in [`bench-results/`](bench-results/).

Any model can sit behind the gate: `--provider anthropic`, `claude-cli`, or
`openai` with `--base-url` for a local vLLM or Ollama server. We have measured
only Claude models, through `claude-cli`. The `anthropic` provider has been
checked with the official SDK against a local stand-in, not yet against the live
API, so send one message through it before a class does.

## Why

Unrestricted AI help can raise performance while you have it and lower it when
you don't. In a field experiment with nearly a thousand Turkish high school
students, plain GPT-4 access improved maths practice scores by 48% and reduced
later unassisted exam scores by 17%; a version with teaching guardrails largely
removed the harm
([Bastani et al., PNAS 2025](https://www.pnas.org/doi/10.1073/pnas.2422633122)).
In a randomised study of 52 developers learning a new library, those using AI
scored 15.4% lower on a quiz afterwards, with no significant time saved
([Shen & Tamkin, v3](https://arxiv.org/abs/2601.20245)).

## Related work

Study and learning modes in Claude, ChatGPT and Gemini, Khanmigo and the CS50
duck all steer a model toward teaching. Research systems go further:
[SHAPE](https://arxiv.org/abs/2604.22134) (ACL 2026) routes tutoring on a
prerequisite mastery graph;
[Pisan (2026)](https://arxiv.org/abs/2608.12292) enforces answer-withholding
with a policy core, a code detector and a model judge;
[Zhao, Knežević and Käser](https://arxiv.org/abs/2604.18660) benchmark tutors
against adversarial students.
[LearnHarness](https://github.com/amosblomqvist/learnharness) is an open-source
learning harness.

What we have not found elsewhere, and what Earned adds: the permission system of
an *agent* (what it may write to your files) driven by what you have personally
proven, with the withheld work kept and released when you earn it. If you know
prior work that does this, please open an issue.

## Development

```bash
python3 scripts/check_tests.py
```

```bash
node scripts/check_ui.js
```

The second needs Node and Playwright. MIT licensed.
