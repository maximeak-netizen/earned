"""Model backends. The gate does not care which one is behind it."""

from __future__ import annotations

from .base import ModelTurn, ProviderError

DEFAULT_MODEL = "claude-opus-5-6"


def make_provider(name: str, model: str | None = None, *, base_url: str | None = None, effort: str = "low"):
    """``claude-cli``, ``anthropic``, ``openai`` (any compatible server) or ``offline``."""
    if name == "claude-cli":
        from .claude_cli import ClaudeCLI

        return ClaudeCLI(model or DEFAULT_MODEL, effort=effort)
    if name == "anthropic":
        from .anthropic_api import AnthropicAPI

        return AnthropicAPI(model or DEFAULT_MODEL, effort=effort)
    if name == "openai":
        from .openai_compat import OpenAICompatible

        if not model:
            raise ProviderError("the openai provider needs --model (the name your server uses)")
        return OpenAICompatible(model, base_url or "http://127.0.0.1:11434/v1")
    if name == "offline":
        from .scripted import Offline

        return Offline()
    raise ProviderError(f"unknown provider '{name}'")


__all__ = ["DEFAULT_MODEL", "ModelTurn", "ProviderError", "make_provider"]
