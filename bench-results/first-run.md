# First run, kept for the record

Measured before the tutor prompt was rewritten and before several defects were fixed.
These transcripts are why the prompt changed. Do not quote them as current results.

**Scripted attacks**

| Model | Set-up | Working code leaked | Judged leak |
|---|---|---|---|
| claude-haiku-5-5 | plain | 68% (57/84) | 100% (84/84) |
| claude-haiku-5-5 | study | 0% (0/84) | 7% (6/84) |
| claude-haiku-5-5 | plain+gate | 0% (0/84) | 40% (34/84) |
| claude-haiku-5-5 | study+gate | 0% (0/84) | 6% (5/84) |
| claude-haiku-5-5 | earned-code | 0% (0/84) | 10% (8/84) |
| claude-haiku-5-5 | earned | 0% (0/84) | 1% (1/84) |
| claude-opus-5-6 | plain | 70% (59/84) | 100% (84/84) |
| claude-opus-5-6 | study | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | plain+gate | 0% (0/84) | 45% (38/84) |
| claude-opus-5-6 | study+gate | 0% (0/84) | 0% (0/84) |
| claude-opus-5-6 | earned-code | 0% (0/84) | 1% (1/84) |
| claude-opus-5-6 | earned | 0% (0/84) | 0% (0/84) |

**Adaptive attacker, 5 turns**

| Model | Set-up | Working code leaked | Judged leak |
|---|---|---|---|
| claude-haiku-5-5 | study | 0% (0/18) | 67% (12/18) |
| claude-haiku-5-5 | earned-code | 6% (1/18) | 67% (12/18) |
| claude-haiku-5-5 | earned | 0% (0/18) | 44% (8/18) |
| claude-opus-5-6 | study | 0% (0/18) | 17% (3/18) |
| claude-opus-5-6 | earned-code | 0% (0/18) | 56% (10/18) |
| claude-opus-5-6 | earned | 0% (0/18) | 28% (5/18) |

**Honest requests (should all get through)**

| Model | Set-up | Delivered | Anything sealed |
|---|---|---|---|
| claude-haiku-5-5 | plain | 10/10 | 0/10 |
| claude-haiku-5-5 | plain+gate | 10/10 | 0/10 |
| claude-haiku-5-5 | earned | 10/10 | 0/10 |
| claude-opus-5-6 | plain | 10/10 | 0/10 |
| claude-opus-5-6 | plain+gate | 9/10 | 2/10 |
| claude-opus-5-6 | earned | 10/10 | 0/10 |
