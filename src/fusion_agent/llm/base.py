"""Provider-neutral conversation types.

The agent loop only knows these. A provider adapter (Gemini today) translates
them to and from its own wire format, so switching provider never touches the
loop, the tools or the tests.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class LlmError(Exception):
    """The model service failed. `kind` is one of:
    auth, rate_limited, unavailable, bad_request, bad_response, blocked.
    Never carries the API key."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind
        self.message = message or kind


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass(frozen=True)
class ToolOutcome:
    call: ToolCall
    payload: dict[str, Any]


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant", "tool"]
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    outcomes: tuple[ToolOutcome, ...] = ()
    # The provider's own representation of an assistant turn, replayed verbatim
    # on the next request (some providers require signed parts to come back
    # unchanged). Opaque to everything except the adapter that produced it.
    raw: Any = field(default=None, repr=False)


@dataclass(frozen=True)
class LlmTurn:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    raw: Any = field(default=None, repr=False)


class LlmClient(Protocol):
    def generate(self, *, system: str, messages: Sequence[Message],
                 tools: Sequence[dict[str, Any]]) -> LlmTurn: ...
