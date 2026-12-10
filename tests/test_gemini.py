from __future__ import annotations

import json
from typing import Any

import pytest
import requests

from fusion_agent.llm import GeminiClient, LlmError, Message, ToolCall, ToolOutcome
from fusion_agent.tools import default_registry

KEY = "test-key-should-never-leak"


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


def client(session: StubSession, sleeps: list[float] | None = None, **kw: Any) -> GeminiClient:
    sink = sleeps if sleeps is not None else []
    return GeminiClient(KEY, "gemini-test-model", session=session,  # type: ignore[arg-type]
                        sleep=sink.append, **kw)


def answer(text: str) -> StubResponse:
    return StubResponse(data={"candidates": [{"content": {"parts": [{"text": text}]}}]})


USER = [Message(role="user", text="hi")]


def test_request_shape_and_key_in_header_only() -> None:
    session = StubSession(answer("hello"))
    turn = client(session).generate(system="be brief", messages=USER,
                                    tools=default_registry().specs())
    sent = session.sent[0]
    assert sent["url"].endswith("/models/gemini-test-model:generateContent")
    assert sent["headers"]["x-goog-api-key"] == KEY
    assert KEY not in json.dumps(sent["json"]) and KEY not in sent["url"]
    body = sent["json"]
    assert body["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert body["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
    declarations = body["tools"][0]["functionDeclarations"]
    assert {d["name"] for d in declarations} >= {"get_credit_summary", "get_my_account"}
    # No-argument tools omit `parameters`, and no JSON-Schema-only keys leak through.
    assert all("parameters" not in d for d in declarations
               if d["name"] not in ("get_my_registered_courses", "plan_cgpa_target",
                                    "get_upcoming_deadlines"))
    assert "additionalProperties" not in json.dumps(body)
    assert turn.text == "hello" and turn.tool_calls == ()


def test_schema_cleaning_keeps_real_parameters() -> None:
    spec = {"name": "t", "description": "d", "input_schema": {
        "type": "object", "additionalProperties": False,
        "properties": {"x": {"type": "string", "additionalProperties": False}},
        "required": ["x"]}}
    session = StubSession(answer("ok"))
    client(session).generate(system="s", messages=USER, tools=[spec])
    params = session.sent[0]["json"]["tools"][0]["functionDeclarations"][0]["parameters"]
    assert params == {"type": "object", "properties": {"x": {"type": "string"}},
                      "required": ["x"]}


def test_function_call_is_parsed_and_raw_parts_replayed_unchanged() -> None:
    parts = [{"functionCall": {"id": "c1", "name": "get_credit_summary", "args": {}},
              "thoughtSignature": "sig-abc"}]
    first = StubResponse(data={"candidates": [{"content": {"role": "model", "parts": parts}}]})
    session = StubSession(first, answer("done"))
    c = client(session)
    turn = c.generate(system="s", messages=USER, tools=[])
    assert turn.tool_calls == (ToolCall(name="get_credit_summary", args={}, id="c1"),)

    history = [*USER,
               Message(role="assistant", tool_calls=turn.tool_calls, raw=turn.raw),
               Message(role="tool", outcomes=(ToolOutcome(turn.tool_calls[0], {"result": 1}),))]
    c.generate(system="s", messages=history, tools=[])
    contents = session.sent[1]["json"]["contents"]
    assert contents[1] == {"role": "model", "parts": parts}  # signature preserved verbatim
    assert contents[2]["parts"][0]["functionResponse"] == {
        "name": "get_credit_summary", "id": "c1", "response": {"result": 1}}


def test_thought_parts_are_not_shown_as_the_answer() -> None:
    data = {"candidates": [{"content": {"parts": [
        {"text": "private reasoning", "thought": True}, {"text": "Public answer."}]}}]}
    turn = client(StubSession(StubResponse(data=data))).generate(
        system="s", messages=USER, tools=[])
    assert turn.text == "Public answer."


@pytest.mark.parametrize("status,body,kind", [
    (401, {"error": {"message": "nope"}}, "auth"),
    (403, {"error": {"message": "nope"}}, "auth"),
    (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "auth"),
    (400, {"error": {"message": "bad field"}}, "bad_request"),
])
def test_client_errors_are_classified(status: int, body: dict, kind: str) -> None:
    with pytest.raises(LlmError) as info:
        client(StubSession(StubResponse(status, body))).generate(
            system="s", messages=USER, tools=[])
    assert info.value.kind == kind and KEY not in str(info.value)


def test_rate_limit_is_retried_then_reported() -> None:
    sleeps: list[float] = []
    session = StubSession(StubResponse(429, {}), StubResponse(429, {}))
    with pytest.raises(LlmError) as info:
        client(session, sleeps).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == "rate_limited" and len(session.sent) == 2 and len(sleeps) == 1


def test_a_retry_can_succeed() -> None:
    session = StubSession(StubResponse(503, {}), answer("recovered"))
    assert client(session).generate(system="s", messages=USER, tools=[]).text == "recovered"


def test_connection_failure_is_unavailable() -> None:
    session = StubSession(requests.ConnectionError("boom"), requests.Timeout("slow"))
    with pytest.raises(LlmError) as info:
        client(session).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == "unavailable"


@pytest.mark.parametrize("response,kind", [
    (StubResponse(data={"promptFeedback": {"blockReason": "SAFETY"}}), "blocked"),
    (StubResponse(data={"candidates": [{"finishReason": "SAFETY", "content": {}}]}), "blocked"),
    (StubResponse(data={}), "bad_response"),
    (StubResponse(200, None, raw=b"<html>"), "bad_response"),
    (StubResponse(data=["not", "a", "dict"]), "bad_response"),
])
def test_unusable_responses_are_classified(response: StubResponse, kind: str) -> None:
    with pytest.raises(LlmError) as info:
        client(StubSession(response)).generate(system="s", messages=USER, tools=[])
    assert info.value.kind == kind


def test_key_is_not_in_repr_and_bad_model_names_are_refused() -> None:
    c = client(StubSession())
    assert KEY not in repr(c)
    with pytest.raises(ValueError):
        GeminiClient(KEY, "../../evil?x=1")
    with pytest.raises(ValueError):
        GeminiClient("", "gemini-test-model")


# ---- transport and shape safety (independent review, Dec 2026) ----------------------------

def test_gemini_redirects_oversize_and_provider_wording() -> None:
    from fusion_agent.llm.base import LlmError
    redirect = StubResponse(302, {})
    with pytest.raises(LlmError) as caught:
        client(StubSession(redirect)).generate(system="s", messages=[Message(role="user", text="hi")],
                                               tools=[])
    assert caught.value.kind == "bad_response" and redirect.closed
    huge = StubResponse(200, raw=b"x" * 2_100_000)
    with pytest.raises(LlmError):
        client(StubSession(huge)).generate(system="s", messages=[Message(role="user", text="hi")],
                                           tools=[])
    quoted = StubResponse(400, {"error": {"message": "prompt said: Alice 21BCS001"}})
    with pytest.raises(LlmError) as caught:
        client(StubSession(quoted)).generate(system="s", messages=[Message(role="user", text="hi")],
                                             tools=[])
    assert "Alice" not in caught.value.message


def test_gemini_malformed_shapes_are_typed_errors() -> None:
    from fusion_agent.llm.base import LlmError
    for data in ({"candidates": ["oops"]}, {"candidates": [{"content": {"parts": "x"}}]},
                 {"candidates": [{"content": {"parts": [
                     {"functionCall": {"name": "get_my_cgpa", "args": "notadict"}}]}}]}):
        with pytest.raises(LlmError) as caught:
            client(StubSession(StubResponse(200, data))).generate(
                system="s", messages=[Message(role="user", text="hi")], tools=[])
        assert caught.value.kind == "bad_response"
