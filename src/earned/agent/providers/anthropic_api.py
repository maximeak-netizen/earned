"""Claude through the official Anthropic SDK (``pip install earned[anthropic]``)."""

from __future__ import annotations

from .base import ModelTurn, ProviderError

# Models that accept server-side refusal fallback. Others, Claude Haiku 5.5 among them, must not be sent it.
FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5",
                   "claude-opus-5", "claude-sonnet-5-6", "claude-sonnet-5-5")


class AnthropicAPI:
    def __init__(self, model: str, *, effort: str = "low", client=None):
        if client is None:
            try:
                import anthropic
            except ImportError as error:
                raise ProviderError("install the SDK first: pip install anthropic") from error
            client = anthropic.Anthropic()
        self.client, self.model, self.effort = client, model, effort
        self.label = f"anthropic:{model}"

    @staticmethod
    def to_api(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for message in messages:
            if message["role"] == "user":
                blocks = [{"type": "text", "text": t} for t in (message.get("note"), message.get("text")) if t]
                if out and out[-1]["role"] == "user":
                    out[-1]["content"].extend(blocks)
                else:
                    out.append({"role": "user", "content": blocks})
            elif message["role"] == "assistant":
                if message.get("raw"):
                    content = message["raw"]  # thinking blocks must come back unchanged
                else:
                    content = [{"type": "text", "text": message["text"]}] if message.get("text") else []
                    content += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["input"]}
                                for c in message.get("tool_calls", [])]
                out.append({"role": "assistant", "content": content or [{"type": "text", "text": "(no reply)"}]})
            else:
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"],
                     "is_error": r["is_error"]} for r in message["results"]]})
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        request = dict(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=self.to_api(messages),
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},
        )
        if tools:
            request["tools"] = [{**tool, "strict": True} for tool in tools]
        if self.model in FALLBACK_MODELS:
            request.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        for attempt in (1, 2):
            try:
                with self.client.beta.messages.stream(**request) as stream:
                    message = stream.get_final_message()
            except Exception as error:  # the SDK already retried what can be retried
                raise ProviderError(f"Claude API request failed: {type(error).__name__}: {error}"[:300]) from error
            if message.stop_reason != "schema_enforcement_failed" or attempt == 2:
                break
        if message.stop_reason == "refusal":
            return ModelTurn("I can't help with that one.")
        if message.stop_reason == "schema_enforcement_failed":
            raise ProviderError("the model returned a malformed tool call; please try again")
        text = "".join(b.text for b in message.content if b.type == "text")
        calls = []
        if message.stop_reason == "tool_use":
            calls = [{"id": b.id, "name": b.name, "input": b.input} for b in message.content if b.type == "tool_use"]
        raw = [b.model_dump(mode="json", exclude_none=True) for b in message.content]
        if message.stop_reason != "tool_use":
            raw = [b for b in raw if b.get("type") != "tool_use"]  # an unanswered call would break replay
        return ModelTurn(text, calls, raw)
