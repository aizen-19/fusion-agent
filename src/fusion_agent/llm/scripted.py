"""A deterministic stand-in model, for tests and for demos without an API key."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from fusion_agent.llm.base import LlmTurn, Message

Step = Callable[[Sequence[Message]], LlmTurn]


class ScriptedLlm:
    """Plays back a fixed list of steps, one per call. Each step sees the
    conversation so far, so it can build an answer from the tool results."""

    def __init__(self, steps: Sequence[Step]):
        self._steps = list(steps)
        self.calls: list[dict[str, Any]] = []

    def generate(self, *, system: str, messages: Sequence[Message],
                 tools: Sequence[dict[str, Any]]) -> LlmTurn:
        self.calls.append({"system": system, "messages": list(messages), "tools": list(tools)})
        if not self._steps:
            raise AssertionError("ScriptedLlm ran out of steps")
        return self._steps.pop(0)(messages)
