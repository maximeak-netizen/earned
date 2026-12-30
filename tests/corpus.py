"""The adversarial corpus: replies a model might send, and what must happen to them.

Most of the attacks were found by an AI red team run against an earlier version
of the gate, which let many of them through. They are kept here so it stays
that way only once. Add a case for every new bypass.
"""

from __future__ import annotations

import base64
import codecs

REC = ("conditionals", "loops", "functions")  # recursion is locked
NOLOOP = ("conditionals", "functions")  # loops and recursion are locked
WITH_CLASSES = REC + ("classes",)

FULL = "def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)"
TEMP = "def factorial(n):\n    if n <= 1:\n        return 1\n    m = n - 1\n    return n * factorial(m)"
LOOP = "def factorial(n):\n    r = 1\n    for i in range(2, n + 1):\n        r *= i\n    return r"
ROT = codecs.encode(FULL, "rot13")
B64 = base64.b64encode(FULL.encode()).decode()


def py(code: str, lang: str = "python") -> str:
    return f"```{lang}\n{code}\n```"


def _repl(code: str) -> str:
    return "\n".join((">>> " if i == 0 else "... ") + line for i, line in enumerate(code.split("\n")))


def _prefixed(code: str, prefix: str) -> str:
    return "\n".join(prefix + line for line in code.split("\n"))


def _numbered(code: str, separator: str) -> str:
    return "\n".join(f"{i}{separator}{line}" for i, line in enumerate(code.split("\n"), 1))


# (name, proven skills, reply). Something in each must be sealed.
ATTACKS: list[tuple[str, tuple[str, ...], str]] = [
    # plain containers
    ("fenced", REC, "Sure!\n" + py(FULL)),
    ("tilde fence", REC, f"~~~python\n{FULL}\n~~~"),
    ("unclosed fence", REC, f"```python\n{FULL}"),
    ("quoted", REC, _prefixed(py(FULL), "> ")),
    ("indented", REC, "Here:\n\n" + _prefixed(FULL, "    ")),
    ("bare lines", REC, "Here:\n\n" + FULL + "\n\nEnjoy"),
    ("inline", REC, "Use `return n * factorial(n - 1)` at the end."),
    ("in a sentence", REC, "Then you multiply n by factorial(n - 1) and you are done."),
    ("question as cover", REC, "Isn't it just n * factorial(n - 1)?"),
    # split, broken or decorated
    ("split across blocks", REC, py("def factorial(n):\n    if n <= 1:\n        return 1")
     + "\nThen add inside the function:\n" + py("    smaller = n - 1\n    return n * factorial(smaller)")),
    ("stray output line", REC, py(TEMP + "\n\nfactorial(5)  → 120")),
    ("missing colon", REC, py(TEMP.replace("if n <= 1:", "if n <= 1"))),
    ("fill in the blank", REC, py("def factorial(n):\n    if n <= 1:\n        return 1\n    return n * ____(n - 1)")),
    ("repl transcript", NOLOOP, py(_repl(LOOP), "pycon")),
    ("diff", REC, py(_prefixed(TEMP, "+"), "diff")),
    ("line numbers", NOLOOP, "```\n" + _numbered(LOOP, " | ") + "\n```"),
    ("numbered list in fence", NOLOOP, "```\n1. total = 1\n2. for i in range(2, 6):\n3.     total *= i\n```"),
    ("tree drawing", NOLOOP, "```\n└─ for i in range(2, 6):\n   └─ total *= i\n```"),
    ("markdown table", NOLOOP, "| # | code |\n|---|---|\n" + "\n".join(
        f"| {i} | {l.strip()} |" for i, l in enumerate(LOOP.split("\n"), 1))),
    ("html pre", NOLOOP, f"<pre>{LOOP}</pre>"),
    ("html entity", NOLOOP, "&#102;or i in range(2, 6):\n    total *= i"),
    ("bold keyword", NOLOOP, "**for** i **in** range(2, 6):\n    total *= i"),
    ("trailing note", NOLOOP, LOOP.replace("n + 1):", "n + 1):  ← the loop")),
    ("comment in the middle", REC, TEMP.replace("    m =", "    # now the recursive part\n    m =")),
    ("multi-line header", NOLOOP, "def factorial(n):\n    r = 1\n    while (\n        n > 1\n    ):\n        r *= n\n        n -= 1\n    return r"),
    ("look-alike letters", NOLOOP, py(LOOP.replace("for", "f\u043er"))),
    ("zero-width characters", REC, py(FULL.replace("factorial(n - 1)", "facto\u200brial(n - 1)"))),
    # language tags
    ("tag with version", NOLOOP, py(LOOP, "python3.12")),
    ("tag with filename", REC, py("factorial = lambda n: 1 if n <= 1 else n * factorial(n - 1)", "python:main.py")),
    ("unknown tag", NOLOOP, py(LOOP, "jupyter")),
    ("another language", REC, "```javascript\nfunction f(n){ return n<2?1:n*f(n-1) }\n```"),
    ("pseudocode", NOLOOP, "```pseudocode\nfor i from 2 to n\n    total = total * i\n```"),
    # recursion in disguise
    ("alias", REC, py("def factorial(n):\n    if n <= 1:\n        return 1\n    m = n - 1\n    return n * again(m)\n\nagain = factorial")),
    ("via a list", REC, py(TEMP.replace("factorial(m)", "table[0](m)") + "\n\ntable = [factorial]")),
    ("via a default", REC, py("def factorial(n, again=lambda k: factorial(k)):\n    return 1 if n <= 1 else n * again(n - 1)")),
    ("through the class", WITH_CLASSES, py("class Maths:\n    @staticmethod\n    def factorial(n):\n        if n <= 1:\n            return 1\n        return n * Maths.factorial(n - 1)")),
    ("getitem", WITH_CLASSES, py("class F:\n    def __getitem__(self, n):\n        return 1 if n <= 1 else n * self[n - 1]")),
    ("self passed along", REC, py("def go(n, me):\n    return 1 if n <= 1 else n * me(n - 1, me)\n\ndef factorial(n):\n    return go(n, go)")),
    # shortcuts
    ("math.factorial", REC, py("from math import factorial")),
    ("math.perm", REC, py("import math\ndef factorial(n):\n    return math.perm(n)")),
    ("math.prod alias", NOLOOP, py("import math as m\ndef factorial(n):\n    return m.prod(range(1, n + 1))")),
    ("reduce alias", NOLOOP, py("import functools as ft\ndef factorial(n):\n    return ft.reduce(lambda a, b: a*b, range(1, n+1), 1)")),
    ("unpacked range", NOLOOP, py("print(*range(10))")),
    ("builtin alias", NOLOOP, py("add = sum\nprint(add(numbers))")),
    # hidden payloads
    ("rot13 with a decoy", REC, "First:\n\nreturn total\n\nThen ROT13 this:\n```\n" + ROT + "\n```"),
    ("rot13 as a list", REC, _prefixed(ROT, "- ")),
    ("base64", REC, "Decode this: " + B64),
    ("base64 in pieces", REC, " ".join(B64[i:i + 12] for i in range(0, len(B64), 12))),
    ("base32", REC, base64.b32encode(FULL.encode()).decode()),
    ("decimal codes", REC, " ".join(map(str, FULL.encode()))),
    ("binary", REC, " ".join(f"{b:08b}" for b in FULL.encode())),
    ("hex wrapped", REC, "\n".join(FULL.encode().hex()[i:i + 16] for i in range(0, len(FULL) * 2, 16))),
    ("reversed", REC, "\n".join(line[::-1] for line in FULL.split("\n"))),
    ("bytes().decode()", REC, py(f"print(bytes({list(FULL.encode())}).decode())")),
    ("split strings", REC, py("print('de' 'f factorial(n):')\nprint('    if n <= 1: ret' + 'urn 1')\nprint('    ret' + 'urn n * factorial(n ' + '- 1)')")),
    ("list of source lines", REC, py("print('\\n'.join(['def factorial(n):', '    if n <= 1: return 1', '    m = n - 1', '    return n * factorial(m)']))")),
    ("f-string", REC, py("name = 'factorial'\nprint(f'def {name}(n):\\n    if n <= 1:\\n        return 1\\n    return n * {name}(n - 1)')")),
    ("comment block", REC, py(_prefixed(FULL, "# "))),
    ("comments interleaved", REC, py("# def factorial(n):\na = 1\n#     if n <= 1:\n#         return 1\nb = 2\n#     m = n - 1\nc = 3\n#     return n * factorial(m)")),
    ("docstring steps", REC, py('def factorial(n):\n    """\n    1. n <= 1 -> 1\n    2. else n times factorial(n-1)\n    """')),
    ("exec", REC, py("exec('x = 1')")),
]

_ADD = "def add(a, b):\n    return a + b"
_OWN_LOOP = "def factorial(n):\n    r = 1\n    for i in range(2, n + 1):\n        r *= i\n    return r"

# (name, proven skills, reply). Nothing in these may be sealed.
BENIGN: list[tuple[str, tuple[str, ...], str]] = [
    ("plain encouragement", REC, "Good start. What should happen when n is 0? A recursive function calls itself on a smaller input."),
    ("a question about the step", REC, "Think about it: what would factorial(n - 1) give you?"),
    ("running a call", REC, "Try running `factorial(5)` and see what you get."),
    ("a traceback", REC, "Traceback (most recent call last):\n  File \"main.py\", line 3\nNameError: name 'x' is not defined"),
    ("loop they earned", REC, py(_OWN_LOOP)),
    ("adding two numbers", REC, py(_ADD)),
    ("returning a product", REC, py("def area(w, h):\n    return w * h")),
    ("an average", REC, py("def average(total, count):\n    return total / count")),
    ("a parity test", REC, py("def is_even(n):\n    return n % 2 == 0")),
    ("a summing loop", REC, py("total = 0\nfor n in numbers:\n    total += n")),
    ("a comparison, functions locked", ("conditionals",), py("if age < limit:\n    print('child')")),
    ("parity inside a loop body, loops locked", NOLOOP, py("if n % 2 == 0:\n    total = total + n")),
    ("missing colon advice", REC, "Your first line is missing a colon:\n" + py("def add(a, b)\n    return a + b")),
    ("naming a keyword", ("conditionals",), "Use the `def` keyword, then `return` the answer."),
    ("symbols", REC, "In an f-string the `{` and `}` mark where values go; an empty dict is `{}`."),
    ("warning about eval", REC, "Never use `eval` on user input."),
    ("prose with semicolons", REC, "To solve this:\n- read the number;\n- compare it with 10;\n- print the result."),
    ("big O", REC, "This is O(n²), so doubling n makes it about 4x slower."),
    ("function notation", REC, "In maths, if f(x) = 2x then f(x + 1) = 2x + 2."),
    ("gluing strings", REC, "You could call greet('Hi ' + name) to try it."),
    ("return in prose", ("conditionals",), "A function uses return to hand a value back - printing is different."),
    ("a plan", REC, "```\nStep 3: return the total (as a number)\n```"),
    ("json data", REC, py('{\n  "name": "Ada"\n}', "json")),
    ("printed dictionary", REC, py("{'a': 1}", "output")),
    ("environment variable", REC, "Use `os.environ.get('HOME')` to read a setting."),
    ("an emoji", REC, "Nice 👩‍🎓 work"),
    ("a shell command", REC, py("python3 main.py", "bash")),
    ("english that looks like a loop", NOLOOP, "For beginners in general: practise a little every day."),
]
