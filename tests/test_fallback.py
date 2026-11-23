from __future__ import annotations

from collections.abc import Sequence

import pytest

from fusion_agent.llm import FallbackLlm, LlmError, LlmTurn, Message
from fusion_agent.llm.scripted import ScriptedLlm


def _fail(kind: str):
    def boom(_m: Sequence[Message]) -> LlmTurn:
        raise LlmError(kind, "detail")
    return boom


def _run(llm: FallbackLlm) -> LlmTurn:
    return llm.generate(system="s", messages=[Message(role="user", text="x")], tools=[])


def test_switches_to_next_model_when_overloaded() -> None:
    llm = FallbackLlm([("a", ScriptedLlm([_fail("unavailable")])),
                       ("b", ScriptedLlm([lambda _m: LlmTurn(text="from b")]))])
    assert _run(llm).text == "from b"


def test_does_not_switch_on_a_bad_key() -> None:
    second = ScriptedLlm([lambda _m: LlmTurn(text="never")])
    llm = FallbackLlm([("a", ScriptedLlm([_fail("auth")])), ("b", second)])
    with pytest.raises(LlmError) as info:
        _run(llm)
    assert info.value.kind == "auth" and not second.calls


def test_raises_last_error_when_all_models_fail() -> None:
    llm = FallbackLlm([("a", ScriptedLlm([_fail("unavailable")])),
                       ("b", ScriptedLlm([_fail("rate_limited")]))])
    with pytest.raises(LlmError) as info:
        _run(llm)
    assert info.value.kind == "rate_limited"
