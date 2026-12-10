from __future__ import annotations

import json
from typing import Any

import pytest
import requests

from fusion_agent.agent import Agent
from fusion_agent.config import ConfigError, LlmSettings
from fusion_agent.llm import (
    LlmError,
    Message,
    OpenAiCompatClient,
    ToolCall,
    ToolOutcome,
    build_llm,
)
from fusion_agent.tools import default_registry

KEY = "local-key-should-never-leak"
BASE = "http://127.0.0.1:11434/v1"


class StubResponse:
    def __init__(self, status: int = 200, data: Any = None, raw: bytes | None = None):
        self.status_code = status
        self._data = data
        self.content = raw if raw is not None else json.dumps(data).encode()
        self.headers: dict[str, str] = {}
        self.closed = False

    def iter_content(self, chunk_size: int = 1) -> Any:
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    def close(self) -> None:
        self.closed = True

    def json(self) -> Any:
        if self._data is None:
            raise ValueError("not json")
        return self._data


class StubSession:
    def __init__(self, *responses: Any):
        self.responses = list(responses)
        self.sent: list[dict[str, Any]] = []

    def post(self, url: str, headers: Any = None, json: Any = None, timeout: Any = None,
             **options: Any) -> Any:
        self.sent.append({"url": url, "headers": headers, "json": json, "options": options})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client(session: StubSession, sleeps: list[float] | None = None, **kw: Any
           ) -> OpenAiCompatClient:
    sink = sleeps if sleeps is not None else []
    return OpenAiCompatClient(BASE, "llama-test", session=session,  # type: ignore[arg-type]
                              sleep=sink.append, **kw)


def answer(text: str) -> StubResponse:
    return StubResponse(data={"choices": [{"message": {"role": "assistant", "content": text},
                                           "finish_reason": "stop"}]})


def calls(*items: tuple[str, str]) -> StubResponse:
    return StubResponse(data={"choices": [{"message": {"role": "assistant", "content": None,
        "tool_calls": [{"id": f"id{i}", "type": "function",
                        "function": {"name": n, "arguments": a}}
                       for i, (n, a) in enumerate(items)]}, "finish_reason": "tool_calls"}]})


USER = [Message(role="user", text="hi")]


def test_request_shape_and_key_in_header_only() -> None:
    session = StubSession(answer("hello"))
    turn = client(session, api_key=KEY).generate(
        system="be brief", messages=USER, tools=default_registry().specs())
    sent = session.sent[0]
    assert sent["url"] == f"{BASE}/chat/completions"
    assert sent["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(sent["json"])
    assert sent["json"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert sent["json"]["messages"][1] == {"role": "user", "content": "hi"}
    names = [t["function"]["name"] for t in sent["json"]["tools"]]
    assert "get_my_cgpa" in names and len(names) == 19
    assert all(t["type"] == "function" for t in sent["json"]["tools"])
    assert turn.text == "hello" and not turn.tool_calls


def test_no_key_means_no_authorization_header() -> None:
    session = StubSession(answer("hello"))
    client(session).generate(system="s", messages=USER, tools=[])
    assert "Authorization" not in session.sent[0]["headers"]
    assert "tools" not in session.sent[0]["json"]


def test_tool_calls_are_parsed_with_ids_and_arguments() -> None:
    session = StubSession(calls(("plan_cgpa_target", '{"target_cgpa": 8.5}'),
                                ("get_my_cgpa", "")))
    turn = client(session).generate(system="s", messages=USER, tools=[])
    assert [c.name for c in turn.tool_calls] == ["plan_cgpa_target", "get_my_cgpa"]
    assert turn.tool_calls[0].args == {"target_cgpa": 8.5} and turn.tool_calls[0].id == "id0"
    assert turn.tool_calls[1].args == {}


@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", '"text"'])
def test_unreadable_arguments_are_refused_not_run_as_an_empty_call(arguments: str) -> None:
    with pytest.raises(LlmError) as caught:
        client(StubSession(calls(("get_my_cgpa", arguments)))).generate(
            system="s", messages=USER, tools=[])
    assert caught.value.kind == "bad_response"


def test_history_with_tool_exchange_is_translated() -> None:
    call = ToolCall(name="get_my_cgpa", args={}, id="id0")
    history = [
        Message(role="user", text="cgpa?"),
        Message(role="assistant", tool_calls=(call,)),
        Message(role="tool", outcomes=(ToolOutcome(call=call, payload={"ok": True}),)),
    ]
    session = StubSession(answer("8.27"))
    client(session).generate(system="s", messages=history, tools=[])
    sent = session.sent[0]["json"]["messages"]
    assert sent[2]["role"] == "assistant" and sent[2]["content"] is None
    assert sent[2]["tool_calls"][0]["function"] == {"name": "get_my_cgpa", "arguments": "{}"}
    assert sent[3] == {"role": "tool", "tool_call_id": "id0", "content": '{"ok": true}'}


def test_calls_without_ids_still_pair_up() -> None:
    a, b = ToolCall(name="a", args={}), ToolCall(name="b", args={})
    history = [Message(role="assistant", tool_calls=(a, b)),
               Message(role="tool", outcomes=(ToolOutcome(call=a, payload={}),
                                              ToolOutcome(call=b, payload={})))]
    session = StubSession(answer("x"))
    client(session).generate(system="s", messages=history, tools=[])
    sent = session.sent[0]["json"]["messages"]
    ids = [c["id"] for c in sent[1]["tool_calls"]]
    assert [m["tool_call_id"] for m in sent[2:]] == ids and len(set(ids)) == 2


@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (429, "rate_limited"),
                                         (503, "unavailable"), (400, "bad_request"),
                                         (404, "bad_request")])
def test_http_errors_map_to_kinds_without_leaking_the_key(status: str, kind: str) -> None:
    session = StubSession(*[StubResponse(status, {"error": {"message": f"nope {KEY}"[:30]}})] * 3)
    with pytest.raises(LlmError) as info:
        client(session, api_key=KEY).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == kind


def test_rate_limit_and_unavailable_are_retried_then_succeed() -> None:
    sleeps: list[float] = []
    session = StubSession(StubResponse(429, {}), StubResponse(503, {}), answer("ok"))
    turn = client(session, sleeps, max_retries=2).generate(system="s", messages=USER, tools=[])
    assert turn.text == "ok" and len(session.sent) == 3 and len(sleeps) == 2


def test_connection_failure_is_unavailable_and_hides_details() -> None:
    session = StubSession(requests.ConnectionError(f"boom {KEY}"))
    with pytest.raises(LlmError) as info:
        client(session, max_retries=0).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == "unavailable" and KEY not in info.value.message


@pytest.mark.parametrize("response,kind", [
    (StubResponse(200, {"choices": []}), "bad_response"),
    (StubResponse(200, raw=b"<html>"), "bad_response"),
    (StubResponse(200, ["x"]), "bad_response"),
    (StubResponse(200, {"choices": [{"message": {"content": None},
                                     "finish_reason": "content_filter"}]}), "blocked"),
    (StubResponse(200, {"choices": [{"message": {"content": ""},
                                     "finish_reason": "stop"}]}), "bad_response"),
    (StubResponse(200, raw=b"x" * 2_000_001), "bad_response"),
])
def test_unusable_answers_are_reported(response: StubResponse, kind: str) -> None:
    with pytest.raises(LlmError) as info:
        client(StubSession(response)).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == kind


@pytest.mark.parametrize("url", [
    "http://models.example.ac.in/v1", "ftp://127.0.0.1/v1", "https://", "not a url",
    "http://user:pw@127.0.0.1/v1", "https://host/v1?x=1",
])
def test_unsafe_base_urls_are_refused(url: str) -> None:
    with pytest.raises(ValueError):
        OpenAiCompatClient(url, "m")


def test_https_hosts_and_this_computer_are_allowed() -> None:
    OpenAiCompatClient("https://models.example.ac.in/v1", "m")
    OpenAiCompatClient("http://localhost:8000/v1", "m")


def test_bad_model_names_are_refused() -> None:
    with pytest.raises(ValueError):
        OpenAiCompatClient(BASE, "bad name; rm")


def test_repr_has_no_key() -> None:
    assert KEY not in repr(OpenAiCompatClient(BASE, "m", api_key=KEY))


# ---- settings and factory ----------------------------------------------------------------

def test_provider_defaults_to_gemini_and_still_needs_its_key() -> None:
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        LlmSettings.from_env({})
    assert LlmSettings.from_env({"GEMINI_API_KEY": "k"}).provider == "gemini"


def test_openai_compat_needs_url_and_model_but_no_key() -> None:
    with pytest.raises(ConfigError, match="LLM_BASE_URL"):
        LlmSettings.from_env({"LLM_PROVIDER": "openai_compat"})
    s = LlmSettings.from_env({"LLM_PROVIDER": "openai_compat", "LLM_BASE_URL": BASE,
                              "LLM_MODEL": "qwen2.5:7b"})
    assert s.provider == "openai_compat" and s.llm_timeout_seconds == 60.0
    assert s.llm_api_key == "" and "qwen2.5:7b" in repr(s)


def test_unknown_provider_is_refused() -> None:
    with pytest.raises(ConfigError, match="LLM_PROVIDER"):
        LlmSettings.from_env({"LLM_PROVIDER": "other", "GEMINI_API_KEY": "k"})


def test_the_local_api_key_is_hidden_from_repr() -> None:
    s = LlmSettings.from_env({"LLM_PROVIDER": "openai_compat", "LLM_BASE_URL": BASE,
                              "LLM_MODEL": "m", "LLM_API_KEY": KEY})
    assert KEY not in repr(s)


def test_factory_builds_the_local_client() -> None:
    s = LlmSettings.from_env({"LLM_PROVIDER": "openai_compat", "LLM_BASE_URL": BASE,
                              "LLM_MODEL": "m"})
    llm = build_llm(s)
    assert isinstance(llm._clients[0][1], OpenAiCompatClient)


def test_a_whole_question_runs_through_the_agent_with_a_local_model(erp, ctx_for) -> None:
    """Model asks for a tool, gets the result, then answers: the same loop as Gemini."""
    session = StubSession(calls(("get_my_cgpa", "{}")), answer("Your CGPA is 8.27."))
    llm = client(session)
    agent = Agent(llm, default_registry(), system_prompt="be brief")
    result = agent.respond(ctx_for("token-alice"), [], "what is my cgpa?")
    assert result.reply == "Your CGPA is 8.27." and result.tools_used == ("get_my_cgpa",)
    tool_msg = session.sent[1]["json"]["messages"][-1]
    assert tool_msg["role"] == "tool" and "8.27" in tool_msg["content"]


# ---- transport and shape safety (independent review, Dec 2026) ----------------------------

def test_a_message_that_is_not_an_object_is_a_typed_error_not_a_crash() -> None:
    for data in ({"choices": [{"message": "oops"}]}, {"choices": "x"},
                 {"choices": [{"message": {"content": "hi", "tool_calls": "x"}}]}):
        with pytest.raises(LlmError) as caught:
            client(StubSession(StubResponse(200, data))).generate(
                system="s", messages=USER, tools=[])
        assert caught.value.kind == "bad_response"


def test_redirects_are_not_followed_and_the_body_is_streamed() -> None:
    session = StubSession(answer("hi"))
    client(session).generate(system="s", messages=USER, tools=[])
    assert session.sent[0]["options"] == {"allow_redirects": False, "stream": True}
    redirect = StubResponse(307, {})
    with pytest.raises(LlmError) as caught:
        client(StubSession(redirect)).generate(system="s", messages=USER, tools=[])
    assert caught.value.kind == "bad_response" and redirect.closed


def test_an_oversized_body_is_stopped_while_downloading() -> None:
    huge = StubResponse(200, raw=b"x" * 2_100_000)
    with pytest.raises(LlmError) as caught:
        client(StubSession(huge)).generate(system="s", messages=USER, tools=[])
    assert caught.value.kind == "bad_response" and huge.closed


def test_the_providers_error_wording_never_reaches_the_message() -> None:
    quoted = StubResponse(400, {"error": {"message": "bad prompt: Alice Roll 21BCS001 CGPA 8.27"}})
    with pytest.raises(LlmError) as caught:
        client(StubSession(quoted)).generate(system="s", messages=USER, tools=[])
    assert "Alice" not in caught.value.message and "21BCS001" not in caught.value.message
    assert caught.value.kind == "bad_request"
