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
