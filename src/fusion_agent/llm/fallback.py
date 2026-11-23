"""Try several models in order when one is overloaded or retired."""
from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fusion_agent.llm.base import LlmClient, LlmError, LlmTurn, Message

log = logging.getLogger("fusion_agent.llm")

# Errors that another model may not have. auth/blocked/bad_response would repeat.
_SWITCH_ON = ("unavailable", "rate_limited", "bad_request")


class FallbackLlm:
    """Calls each client in turn until one answers.

    Known limit: a model's signed "thought" parts are replayed unchanged, so a
    switch in the middle of a tool exchange may be rejected by the next model
    (bad_request). That fails safely with a friendly reply and the next question
    starts cleanly. Switching on the first call of a question is the common case.
    """

    def __init__(self, clients: Sequence[tuple[str, LlmClient]]) -> None:
        if not clients:
            raise ValueError("at least one client is required")
        self._clients = list(clients)

    def generate(self, *, system: str, messages: Sequence[Message],
                 tools: Sequence[dict[str, Any]]) -> LlmTurn:
        last: LlmError | None = None
        for name, client in self._clients:
            try:
                return client.generate(system=system, messages=messages, tools=tools)
            except LlmError as exc:
                if exc.kind not in _SWITCH_ON:
                    raise
                last = exc
                log.warning("llm.fallback model=%s kind=%s", name, exc.kind)
        assert last is not None
        raise last
