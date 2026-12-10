"""Security-review finding 14: figures in a reply must come from the student's own data."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from fusion_agent.agent import Agent
from fusion_agent.agent.verify import (
    MAX_REPORTED,
    evidence_text,
    notice_for,
    unverified_figures,
)
from fusion_agent.llm import LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.tools import default_registry
from fusion_agent.web import create_app

EVIDENCE = ('{"cgpa": 8.2666, "total": 80, "remaining": 68, "to_date": "2026-11-24", '
            '"from_time": "09:00", "big": 100000}')


@pytest.mark.parametrize("reply", [
    "Your CGPA is 8.2666.",                    # exact
    "Your CGPA is 8.27.",                      # rounded
    "Your CGPA is 8.26.",                      # cut
    "Your CGPA is 8.3.",                       # rounded to one place
    "You have earned 80 credits and need 68 more.",
    "The last day is 24 November 2026.",       # date reworded
    "Registration opens at 09:00.",
    "That is 1,00,000 rupees.",                # Indian digit grouping
    "1. First point\n2. Second point",         # list markers are not figures
    "You have 2 slots and 3 requests.",        # small whole numbers are not checked
])
def test_grounded_replies_pass(reply: str) -> None:
    assert unverified_figures(reply, EVIDENCE) == ()


@pytest.mark.parametrize("reply,expected", [
    ("Your CGPA is 8.9.", ("8.9",)),
    ("You have earned 90 credits.", ("90",)),
    ("Your CGPA is 8.27 and you need 11.5.", ("11.5",)),
    ("The deadline is 25 November.", ("25",)),
    ("Total 91 and 91 again.", ("91",)),               # reported once
    ("Your CGPA is 8.0.", ("8.0",)),                   # a decimal is never "small"
])
def test_ungrounded_figures_are_reported(reply: str, expected: tuple[str, ...]) -> None:
    assert unverified_figures(reply, EVIDENCE) == expected


def test_a_whole_number_is_not_accepted_by_rounding() -> None:
    assert unverified_figures("You have 11 credits.", '{"x": 11.4}') == ("11",)


def test_nothing_is_grounded_without_evidence() -> None:
    assert unverified_figures("Your CGPA is 8.5.", "") == ("8.5",)


def test_the_report_is_capped() -> None:
    reply = " ".join(f"{n}.5" for n in range(20, 40))
    assert len(unverified_figures(reply, "")) == MAX_REPORTED


def test_what_the_student_typed_counts_as_evidence() -> None:
    evidence = evidence_text("", [Message(role="user", text="Can I reach 8.5 by semester 8?")])
    assert unverified_figures("A target of 8.5 is your goal.", evidence) == ()


def test_notice_wording() -> None:
    assert notice_for((), ()) == ""
    assert notice_for(("get_my_cgpa",), ()) == (
        "From your Fusion record. Check Fusion for official results.")
    both = notice_for(("get_my_cgpa",), ("9.9", "12"))
    assert "9.9, 12" in both and "check them in Fusion" in both


# ---- through the agent and the web layer ---------------------------------------------------

def _ask(name: str) -> Any:
    return lambda _m: LlmTurn(text="", tool_calls=(ToolCall(name, {}, f"id-{name}"),))


def _say(text: str) -> Any:
    return lambda _m: LlmTurn(text=text)


def test_a_wrong_figure_in_an_answer_is_flagged(ctx_for) -> None:
    llm = ScriptedLlm([_ask("get_my_cgpa"), _say("Your CGPA is 9.91.")])
    outcome = Agent(llm, default_registry()).respond(ctx_for("token-alice"), [], "cgpa?")
    assert outcome.stopped == "answered" and outcome.unverified == ("9.91",)


def test_a_correct_figure_is_not_flagged(ctx_for) -> None:
    llm = ScriptedLlm([_ask("get_my_cgpa"), _say("Your CGPA is 8.27.")])
    outcome = Agent(llm, default_registry()).respond(ctx_for("token-alice"), [], "cgpa?")
    assert outcome.unverified == ()


def test_a_figure_with_no_tool_call_at_all_is_flagged(ctx_for) -> None:
    llm = ScriptedLlm([_say("Your CGPA is 8.27, I am sure.")])
    outcome = Agent(llm, default_registry()).respond(ctx_for("token-alice"), [], "cgpa?")
    assert outcome.unverified == ("8.27",)


def test_an_earlier_tool_result_in_the_conversation_still_counts(ctx_for) -> None:
    first = Agent(ScriptedLlm([_ask("get_my_cgpa"), _say("Your CGPA is 8.27.")]),
                  default_registry()).respond(ctx_for("token-alice"), [], "cgpa?")
    again = Agent(ScriptedLlm([_say("As I said, 8.27.")]), default_registry()).respond(
        ctx_for("token-alice"), list(first.messages), "remind me")
    assert again.unverified == ()


def test_the_web_reply_carries_a_notice(erp) -> None:
    steps: Sequence[Any] = [_ask("get_my_cgpa"), _say("Your CGPA is 9.91.")]
    app = create_app(erp=erp, agent=Agent(ScriptedLlm(steps), default_registry()))
    body = app.test_client().post(
        "/api/chat", json={"message": "cgpa?"},
        headers={"Authorization": "Token token-alice"}).get_json()
    assert "From your Fusion record" in body["notice"]
    assert "9.91" in body["notice"] and "check them in Fusion" in body["notice"]


def test_small_talk_has_an_empty_notice(erp) -> None:
    app = create_app(erp=erp, agent=Agent(ScriptedLlm([_say("Hello!")]), default_registry()))
    body = app.test_client().post(
        "/api/chat", json={"message": "hi"},
        headers={"Authorization": "Token token-alice"}).get_json()
    assert body["notice"] == ""
