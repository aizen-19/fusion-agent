from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import date
from typing import Any

import pytest
from flask.testing import FlaskClient

from fusion_agent.agent import Agent
from fusion_agent.agent.prompt import SYSTEM_PROMPT
from fusion_agent.erp import ErpClient
from fusion_agent.llm import LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.mock_erp.fixtures import SUBMITTED_DROPS
from fusion_agent.tools import ToolContext, default_registry
from fusion_agent.tools.actions import ACTIONS_PROMPT, PROPOSE_DROP
from fusion_agent.web import create_app
from fusion_agent.web.sessions import SessionStore

TODAY = date(2026, 11, 19)
GOOD: dict[str, Any] = {"course_code": "CS302"}


@pytest.fixture(autouse=True)
def clean_mock() -> Iterator[None]:
    SUBMITTED_DROPS.clear()
    yield
    SUBMITTED_DROPS.clear()


def ctx(erp: ErpClient, token: str = "token-alice") -> ToolContext:
    return ToolContext(erp=erp, token=token, today=lambda: TODAY)


def propose(**args: Any) -> Callable[[Sequence[Message]], LlmTurn]:
    return lambda _m: LlmTurn(text="", tool_calls=(ToolCall("propose_course_drop", args, "p1"),))


def say(text: str) -> Callable[[Sequence[Message]], LlmTurn]:
    return lambda _m: LlmTurn(text=text)


def client_for(erp: ErpClient, steps: list[Any], *, actions: bool = True,
               store: SessionStore | None = None) -> FlaskClient:
    registry = default_registry(enable_actions=actions)
    agent = Agent(ScriptedLlm(steps), registry)
    return create_app(erp=erp, agent=agent, registry=registry, sessions=store).test_client()


def auth(token: str = "token-alice") -> dict[str, str]:
    return {"Authorization": f"Token {token}"}


def ask_for_drop(client: FlaskClient, token: str = "token-alice") -> dict[str, Any]:
    r = client.post("/api/chat", json={"message": "drop CS302"}, headers=auth(token))
    return {"sid": r.get_json()["session_id"], **r.get_json()}


# ---- the proposal tool ----------------------------------------------------------

def test_proposal_looks_the_course_up_in_the_students_own_list(erp: ErpClient) -> None:
    result = PROPOSE_DROP.run(ctx(erp), GOOD)
    assert result.ok and result.pending is not None
    assert result.pending.executor == "submit_course_drop"
    assert result.pending.args == {"registration_id": 102}  # found by us, not typed by the model
    assert "Databases" in result.pending.summary and "NOTHING has been submitted" in str(result.data)
    assert not SUBMITTED_DROPS


def test_code_matching_ignores_case_and_spaces(erp: ErpClient) -> None:
    result = PROPOSE_DROP.run(ctx(erp), {"course_code": " cs 302 "})
    assert result.pending is not None and result.pending.args == {"registration_id": 102}


@pytest.mark.parametrize("args", [
    {"course_code": "EC201"},        # Bob's course, not Alice's
    {"course_code": "NOPE999"},      # not registered at all
])
def test_courses_that_are_not_yours_to_drop_get_no_pending_action(
        erp: ErpClient, args: dict[str, str]) -> None:
    result = PROPOSE_DROP.run(ctx(erp), args)
    assert not result.ok and result.pending is None and result.error == "not_found"
    assert "Signals" not in str(result.message)  # nothing about other people's courses


def test_blank_code_and_extra_arguments_are_refused(erp: ErpClient) -> None:
    assert PROPOSE_DROP.run(ctx(erp), {"course_code": "  "}).error == "invalid_arguments"
    for extra in ({"registration_id": 201}, {"student_id": "20XB002"}):
        assert PROPOSE_DROP.run(ctx(erp), {**GOOD, **extra}).error == "invalid_arguments"
    assert PROPOSE_DROP.run(ctx(erp), {}).error == "invalid_arguments"


def test_pg_phd_and_staff_cannot_even_propose(erp: ErpClient) -> None:
    for token in ("token-staff", "token-pg"):
        assert PROPOSE_DROP.run(ctx(erp, token), GOOD).error == "not_permitted"


def test_the_executor_is_invisible_and_uncallable_by_the_model(erp: ErpClient) -> None:
    registry = default_registry(enable_actions=True)
    assert "submit_course_drop" not in registry.names()
    assert "submit_course_drop" not in str(registry.specs())
    assert registry.run("submit_course_drop", ctx(erp), {"registration_id": 102}
                        ).error == "unknown_tool"
    assert not SUBMITTED_DROPS


def test_actions_are_off_by_default() -> None:
    registry = default_registry()
    assert "propose_course_drop" not in registry.names() and not registry.has_actions


def test_prompts_keep_the_read_only_rule_and_add_the_confirm_rule() -> None:
    assert "cannot change anything" in " ".join(SYSTEM_PROMPT.split())
    assert "press Confirm" in ACTIONS_PROMPT and "Never say it has been" in ACTIONS_PROMPT


def test_model_is_told_todays_date(erp: ErpClient) -> None:
    llm = ScriptedLlm([say("ok")])
    Agent(llm, default_registry()).respond(ctx(erp), [], "hi")
    assert "Thursday, 19 November 2026" in llm.calls[0]["system"]


# ---- the confirm flow over HTTP ---------------------------------------------------

def test_nothing_is_sent_until_confirm_then_it_is_sent_once_as_the_caller(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Please press Confirm.")])
    first = ask_for_drop(client)
    assert first["pending"]["summary"].startswith("Request to DROP CS302")
    assert not SUBMITTED_DROPS  # a proposal alone changes nothing

    body = {"session_id": first["sid"], "action_id": first["pending"]["id"]}
    done = client.post("/api/confirm", json=body, headers=auth())
    assert done.get_json()["ok"] is True
    assert len(SUBMITTED_DROPS) == 1 and SUBMITTED_DROPS[0]["applicant"] == "20XA001"
    assert SUBMITTED_DROPS[0]["registration_id"] == 102

    again = client.post("/api/confirm", json=body, headers=auth())  # replay / double click
    assert again.status_code == 404 and len(SUBMITTED_DROPS) == 1


def test_typing_yes_in_chat_does_not_send_anything(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm."), say("Use the button.")])
    first = ask_for_drop(client)
    client.post("/api/chat", json={"message": "yes confirm it", "session_id": first["sid"]},
                headers=auth())
    assert not SUBMITTED_DROPS


def test_a_new_message_cancels_an_unconfirmed_proposal(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm."), say("Sure")])
    first = ask_for_drop(client)
    client.post("/api/chat", json={"message": "actually never mind", "session_id": first["sid"]},
                headers=auth())
    r = client.post("/api/confirm", json={"session_id": first["sid"],
                                          "action_id": first["pending"]["id"]}, headers=auth())
    assert r.status_code == 404 and not SUBMITTED_DROPS


def test_cancel_sends_nothing(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm.")])
    first = ask_for_drop(client)
    body = {"session_id": first["sid"], "action_id": first["pending"]["id"]}
    assert client.post("/api/cancel", json=body, headers=auth()).get_json()["ok"] is True
    assert client.post("/api/confirm", json=body, headers=auth()).status_code == 404
    assert not SUBMITTED_DROPS


def test_someone_else_cannot_confirm_my_action(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm.")])
    first = ask_for_drop(client, "token-alice")
    body = {"session_id": first["sid"], "action_id": first["pending"]["id"]}
    assert client.post("/api/confirm", json=body, headers=auth("token-bob")).status_code == 404
    assert not SUBMITTED_DROPS
    assert client.post("/api/confirm", json=body, headers={}).status_code == 401


def test_a_guessed_action_id_does_nothing(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm.")])
    first = ask_for_drop(client)
    r = client.post("/api/confirm", json={"session_id": first["sid"], "action_id": "0" * 16},
                    headers=auth())
    assert r.status_code == 404 and not SUBMITTED_DROPS


def test_expired_proposals_cannot_be_confirmed(erp: ErpClient) -> None:
    now = [0.0]
    store = SessionStore(clock=lambda: now[0])
    client = client_for(erp, [propose(**GOOD), say("Press Confirm.")], store=store)
    first = ask_for_drop(client)
    now[0] = 301
    r = client.post("/api/confirm", json={"session_id": first["sid"],
                                          "action_id": first["pending"]["id"]}, headers=auth())
    assert r.status_code == 404 and not SUBMITTED_DROPS


def test_client_cannot_change_what_gets_sent(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm.")])
    first = ask_for_drop(client)
    client.post("/api/confirm", json={
        "session_id": first["sid"], "action_id": first["pending"]["id"],
        "registration_id": 201, "course_code": "EC201", "args": {"x": 1}}, headers=auth())
    assert [d["registration_id"] for d in SUBMITTED_DROPS] == [102]  # not Bob's 201


def test_when_fusion_does_not_answer_the_write_is_sent_once_not_retried(
        erp: ErpClient, sleeps: list[float]) -> None:
    result = default_registry(enable_actions=True).execute_action(
        "submit_course_drop", ToolContext(erp=erp, token="token-down"), {"registration_id": 102})
    assert result.error == "erp_unavailable"
    assert not sleeps and not SUBMITTED_DROPS  # one attempt only: no repeat of a possible write


def test_web_tells_the_person_to_check_when_the_outcome_is_unknown(erp: ErpClient) -> None:
    client = client_for(erp, [propose(course_code="CS301"), say("Press Confirm.")])
    first = ask_for_drop(client, "token-flaky")  # reads work, the write answers 503
    r = client.post("/api/confirm", json={"session_id": first["sid"],
                                          "action_id": first["pending"]["id"]},
                    headers=auth("token-flaky"))
    assert r.get_json()["ok"] is False and "check" in r.get_json()["message"].lower()
    assert not SUBMITTED_DROPS


def test_confirm_is_refused_when_actions_are_switched_off(erp: ErpClient) -> None:
    client = client_for(erp, [say("hi")], actions=False)
    sid = client.post("/api/chat", json={"message": "x"}, headers=auth()).get_json()["session_id"]
    r = client.post("/api/confirm", json={"session_id": sid, "action_id": "a" * 16},
                    headers=auth())
    assert r.status_code == 404 and not SUBMITTED_DROPS


def test_rejection_from_fusion_is_reported_plainly(erp: ErpClient) -> None:
    client = client_for(erp, [propose(**GOOD), say("Press Confirm."), propose(**GOOD),
                              say("Press Confirm.")])
    body = {"session_id": "", "action_id": ""}
    for _ in range(2):  # the second proposal is for a drop that is already pending
        first = ask_for_drop(client)
        body = {"session_id": first["sid"], "action_id": first["pending"]["id"]}
        r = client.post("/api/confirm", json=body, headers=auth())
    answer = r.get_json()
    assert answer["ok"] is False and "already pending" in answer["message"]
    assert len(SUBMITTED_DROPS) == 1


def test_ui_has_confirm_and_cancel_and_stays_safe() -> None:
    from pathlib import Path

    import fusion_agent.web.app as web_app
    js = (Path(web_app.__file__).parent / "static" / "chat.js").read_text()
    assert "/api/confirm" in js and "/api/cancel" in js and "yes.disabled = true" in js
    assert "innerHTML" not in js


def test_a_201_created_answer_counts_as_success_and_the_ids_are_the_callers_own(
        erp: ErpClient) -> None:
    registry = default_registry(enable_actions=True)
    done = registry.execute_action("submit_course_drop", ctx(erp), {"registration_id": 102})
    assert done.ok and done.data is not None and done.data["status"] == "pending"
    # Another student's registration id is refused by the ERP itself (belt and braces).
    other = registry.execute_action("submit_course_drop", ctx(erp), {"registration_id": 201})
    assert other.error == "not_found" and len(SUBMITTED_DROPS) == 1


def test_a_duplicate_request_is_a_plain_rejection_not_an_unknown_outcome(erp: ErpClient) -> None:
    registry = default_registry(enable_actions=True)
    registry.execute_action("submit_course_drop", ctx(erp), {"registration_id": 102})
    again = registry.execute_action("submit_course_drop", ctx(erp), {"registration_id": 102})
    assert again.error == "rejected" and "already pending" in str(again.message)
