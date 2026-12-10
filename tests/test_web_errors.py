"""What happens when things go wrong, and what the logs are allowed to contain."""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from examples.confirm_before_act.course_drop import demo_registry
from flask.testing import FlaskClient

from fusion_agent.agent import Agent
from fusion_agent.erp import ErpClient
from fusion_agent.llm import LlmError, LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.mock_erp.fixtures import SUBMITTED_DROPS
from fusion_agent.tools import default_registry
from fusion_agent.web import create_app

Step = Callable[[Sequence[Message]], LlmTurn]
DROP: dict[str, Any] = {"course_code": "CS302"}


def make(erp: ErpClient, steps: list[Step], actions: bool = False) -> FlaskClient:
    registry = demo_registry() if actions else default_registry()
    return create_app(erp=erp, agent=Agent(ScriptedLlm(steps), registry),
                      registry=registry).test_client()


def auth(token: str = "token-alice") -> dict[str, str]:
    return {"Authorization": f"Token {token}"}


def call(name: str, **args: Any) -> Step:
    return lambda _m: LlmTurn(text="", tool_calls=(ToolCall(name, args, "c1"),))


def say(text: str) -> Step:
    return lambda _m: LlmTurn(text=text)


def test_every_response_carries_a_request_id_that_matches_the_body(erp: ErpClient) -> None:
    client = make(erp, [say("hi")])
    r = client.post("/api/chat", json={"message": "x"}, headers=auth())
    assert r.headers["X-Request-ID"] == r.get_json()["request_id"]
    assert client.get("/healthz").headers["X-Request-ID"]
    assert client.post("/api/chat", json={"message": "x"}).headers["X-Request-ID"]  # 401 too


def test_model_outage_is_a_friendly_answer_not_a_server_error(erp: ErpClient) -> None:
    def down(_m: Sequence[Message]) -> LlmTurn:
        raise LlmError("unavailable", "upstream said 503 with secret detail")
    r = make(erp, [down]).post("/api/chat", json={"message": "x"}, headers=auth())
    body = r.get_json()
    assert r.status_code == 200 and body["stopped"] == "llm_error"
    assert "secret detail" not in r.get_data(as_text=True)


def test_erp_outage_reaches_the_user_as_a_plain_sentence(erp: ErpClient) -> None:
    def relay(m: Sequence[Message]) -> LlmTurn:
        tool = next(x for x in reversed(m) if x.role == "tool")
        return LlmTurn(text=tool.outcomes[0].payload["result"]["message"])
    client = make(erp, [call("get_credit_summary"), relay])
    r = client.post("/api/chat", json={"message": "credits"}, headers=auth("token-down"))
    # Caught at the door now: no model time is spent while Fusion is down.
    assert r.status_code == 503 and "not responding" in r.get_json()["message"]


def test_dead_session_token_reaches_the_user_as_sign_in_again(erp: ErpClient) -> None:
    def relay(m: Sequence[Message]) -> LlmTurn:
        tool = next(x for x in reversed(m) if x.role == "tool")
        return LlmTurn(text=tool.outcomes[0].payload["result"]["message"])
    client = make(erp, [call("get_credit_summary"), relay])
    r = client.post("/api/chat", json={"message": "credits"}, headers=auth("token-revoked"))
    assert r.status_code == 401 and "sign in" in r.get_json()["message"].lower()


@pytest.mark.parametrize("kwargs", [
    {"data": "not json at all", "content_type": "application/json"},
    {"data": "[1, 2, 3]", "content_type": "application/json"},
    {"data": "message=hi", "content_type": "application/x-www-form-urlencoded"},
    {"data": "", "content_type": "application/json"},
])
def test_malformed_requests_are_400_not_500(erp: ErpClient, kwargs: dict[str, str]) -> None:
    r = make(erp, [say("never")]).post("/api/chat", headers=auth(), **kwargs)
    assert r.status_code == 400


def test_wrong_methods_and_unknown_paths(erp: ErpClient) -> None:
    client = make(erp, [])
    assert client.get("/api/chat").status_code == 405
    assert client.get("/api/confirm").status_code == 405
    assert client.get("/nope").status_code == 404
    assert client.get("/nope").get_json()["error"] == "http_error"


def test_logs_never_contain_tokens_or_what_the_person_typed(
        erp: ErpClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client = make(erp, [call("propose_course_drop", **DROP), say("Please press Confirm."),
                        call("get_credit_summary"), say("done")], actions=True)
    first = client.post("/api/chat", json={"message": "drop CS302 please, zebra reason"},
                        headers=auth("token-alice")).get_json()
    client.post("/api/confirm", json={"session_id": first["session_id"],
                                      "action_id": first["pending"]["id"]},
                headers=auth("token-alice"))
    client.post("/api/chat", json={"message": "what are my credits, giraffe"},
                headers=auth("token-bob"))
    client.post("/api/chat", json={"message": "x"}, headers=auth("token-revoked"))
    text = caplog.text
    for secret in ("token-alice", "token-bob", "token-revoked", "zebra", "giraffe"):
        assert secret not in text, secret
    assert "chat req=" in text and "action req=" in text  # but we do keep an audit trail
    SUBMITTED_DROPS.clear()


def test_audit_line_records_who_what_and_how_long_but_not_content(
        erp: ErpClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="fusion_agent.web")
    make(erp, [call("get_credit_summary"), say("ok")]).post(
        "/api/chat", json={"message": "x"}, headers=auth())
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("chat req="))
    for field in ("who=", "stopped=answered", "tools=get_credit_summary", "ms="):
        assert field in line
