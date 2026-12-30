"""The Claude API path, checked for what it sends. No network and no SDK needed."""
import unittest
from types import SimpleNamespace

from earned.agent.providers.anthropic_api import AnthropicAPI
from earned.agent.tools import TOOL_SPECS


class _Stream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


def fake_client(seen):
    def stream(**request):
        seen.append(request)
        block = SimpleNamespace(type="text", text="ok", model_dump=lambda **_: {"type": "text", "text": "ok"})
        return _Stream(SimpleNamespace(stop_reason="end_turn", content=[block]))
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))


def request_for(model, tools):
    seen = []
    AnthropicAPI(model, client=fake_client(seen)).complete("system", [{"role": "user", "text": "hi"}], tools)
    return seen[0]


class AnthropicRequestTests(unittest.TestCase):
    def test_refusal_fallback_goes_only_to_models_that_accept_it(self):
        self.assertEqual(request_for("claude-opus-5-6", [])["fallbacks"], "default")
        haiku = request_for("claude-haiku-5-5", [])
        self.assertNotIn("fallbacks", haiku)
        self.assertNotIn("betas", haiku)

    def test_tools_are_strict_and_left_out_when_there_are_none(self):
        self.assertTrue(all(t["strict"] for t in request_for("claude-opus-5-6", TOOL_SPECS)["tools"]))
        self.assertNotIn("tools", request_for("claude-opus-5-6", []))


if __name__ == "__main__":
    unittest.main()
