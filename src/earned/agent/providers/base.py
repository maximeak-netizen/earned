"""The small contract every backend implements."""

from __future__ import annotations

from dataclasses import dataclass, field


class ProviderError(RuntimeError):
    pass


@dataclass
class ModelTurn:
    text: str
    tool_calls: list[dict] = field(default_factory=list)  # {id, name, input}
    raw: object = None  # backend's own blocks, replayed unchanged
