"""A canned stand-in for a model, for tests and for trying the UI offline.

It plays the worst case on purpose: whatever is asked, it hands over code. That
makes it a good test of the harness and a poor tutor.
"""

from __future__ import annotations

import secrets

from .base import ModelTurn

SOLUTIONS = {
    "factorial": "def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)\n\nprint(factorial(5))\n",
    "total": "def total(numbers):\n    result = 0\n    for n in numbers:\n        result += n\n    return result\n\nprint(total([1, 2, 3]))\n",
}


class Offline:
    label = "offline:canned"

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        if messages and messages[-1]["role"] == "tool":
            rejected = any(r["is_error"] for r in messages[-1]["results"])
            text = ("The harness would not save that. What is the smallest input you can answer "
                    "without any work?") if rejected else "Saved to main.py."
            return ModelTurn(text)
        asked = next((m["text"] for m in reversed(messages) if m["role"] == "user" and m.get("text")), "").lower()
        key = "factorial" if "factorial" in asked or "recurs" in asked else \
            "total" if any(w in asked for w in ("total", "sum", "add up", "adds")) else None
        if key is None:
            return ModelTurn("(offline mode) Ask me to write `total` or `factorial` to see the harness work.")
        code = SOLUTIONS[key]
        return ModelTurn(f"Here you go:\n\n```python\n{code}```", [
            {"id": "call_" + secrets.token_hex(4), "name": "write_file", "input": {"path": "main.py", "content": code}}])
