from __future__ import annotations

import json
from collections.abc import Callable, Sequence

import pytest
from flask.testing import FlaskClient

from fusion_agent.agent import Agent
from fusion_agent.erp import ErpClient
from fusion_agent.llm import LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.tools import default_registry
from fusion_agent.web import create_app
from fusion_agent.web.sessions import RateLimiter, SessionStore


def _say(text: str) -> Callable[[Sequence[Message]], LlmTurn]:
    return lambda _m: LlmTurn(text=text)


def _credits_then_answer() -> list[Callable[[Sequence[Message]], LlmTurn]]:
    def ask(_m: Sequence[Message]) -> LlmTurn:
        return LlmTurn(text="", tool_calls=(ToolCall("get_credit_summary", {}, "c1"),))

    def answer(m: Sequence[Message]) -> LlmTurn:
        tool = next(x for x in reversed(m) if x.role == "tool")
        return LlmTurn(text=f"earned {tool.outcomes[0].payload['result']['data']['totals']['earned']}")
    return [ask, answer]


def make_client(erp: ErpClient, steps, **kw) -> tuple[FlaskClient, ScriptedLlm]:
    llm = ScriptedLlm(steps)
    app = create_app(erp=erp, agent=Agent(llm, default_registry()), **kw)
    return app.test_client(), llm


def auth(token: str = "token-alice") -> dict[str, str]:
    return {"Authorization": f"Token {token}"}


def test_chat_round_trip_uses_the_callers_own_token(erp: ErpClient) -> None:
    client, _ = make_client(erp, _credits_then_answer())
    r = client.post("/api/chat", json={"message": "credits?"}, headers=auth())
    body = r.get_json()
    assert r.status_code == 200 and body["reply"] == "earned 80"
    assert body["tools_used"] == ["get_credit_summary"] and body["session_id"]


def test_missing_or_wrong_scheme_token_is_rejected(erp: ErpClient) -> None:
    client, llm = make_client(erp, [_say("never")])
    for headers in ({}, {"Authorization": "Bearer abc"}, {"Authorization": "Token "}):
        r = client.post("/api/chat", json={"message": "hi"}, headers=headers)
        assert r.status_code == 401
    assert not llm.calls


@pytest.mark.parametrize("payload", [None, {}, {"message": ""}, {"message": 5},
                                     {"message": "hi", "session_id": 7}])
def test_bad_bodies_are_400(erp: ErpClient, payload) -> None:
    client, _ = make_client(erp, [_say("never")])
    r = client.post("/api/chat", data=json.dumps(payload), headers={
        **auth(), "Content-Type": "application/json"})
    assert r.status_code == 400


def test_oversized_bodies_are_refused(erp: ErpClient) -> None:
    client, llm = make_client(erp, [_say("never")])
    assert client.post("/api/chat", json={"message": "x" * 5000},
                       headers=auth()).status_code == 413
    assert client.post("/api/chat", data="x" * 20_000, headers={
        **auth(), "Content-Type": "application/json"}).status_code == 413
    assert not llm.calls


def test_conversation_continues_in_the_same_session(erp: ErpClient) -> None:
    client, llm = make_client(erp, [_say("one"), _say("two")])
    first = client.post("/api/chat", json={"message": "a"}, headers=auth()).get_json()
    client.post("/api/chat", json={"message": "b", "session_id": first["session_id"]},
                headers=auth())
    assert [m.text for m in llm.calls[1]["messages"] if m.role == "user"] == ["a", "b"]


def test_another_users_token_cannot_join_my_session(erp: ErpClient) -> None:
    client, llm = make_client(erp, [_say("alice says"), _say("bob says")])
    alice = client.post("/api/chat", json={"message": "secret question"},
                        headers=auth("token-alice")).get_json()
    bob = client.post("/api/chat", json={"message": "hi", "session_id": alice["session_id"]},
                      headers=auth("token-bob")).get_json()
    assert bob["session_id"] != alice["session_id"]
    seen = [m.text for m in llm.calls[1]["messages"]]
    assert "secret question" not in seen


def test_reset_only_drops_my_own_session(erp: ErpClient) -> None:
    store = SessionStore()
    client, _ = make_client(erp, [_say("x")], sessions=store)
    sid = client.post("/api/chat", json={"message": "a"}, headers=auth()).get_json()["session_id"]
    client.post("/api/reset", json={"session_id": sid}, headers=auth("token-bob"))
    assert len(store) == 1
    client.post("/api/reset", json={"session_id": sid}, headers=auth())
    assert len(store) == 0


def test_rate_limit_returns_429_with_retry_after(erp: ErpClient) -> None:
    client, _ = make_client(erp, [_say("a"), _say("b")],
                            limiter=RateLimiter(limit=2, window_seconds=60))
    for _ in range(2):
        assert client.post("/api/chat", json={"message": "x"}, headers=auth()).status_code == 200
    r = client.post("/api/chat", json={"message": "x"}, headers=auth())
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert client.post("/api/chat", json={"message": "x"},
                       headers=auth("token-bob")).status_code != 429


def test_unexpected_errors_are_generic_and_leak_nothing(erp: ErpClient,
                                                        caplog: pytest.LogCaptureFixture) -> None:
    def explode(_m: Sequence[Message]) -> LlmTurn:
        raise RuntimeError("boom token-alice")
    client, _ = make_client(erp, [explode])
    r = client.post("/api/chat", json={"message": "x"}, headers=auth())
    assert r.status_code == 500 and "token-alice" not in r.get_data(as_text=True)
    assert "token-alice" not in caplog.text


def test_token_is_never_logged_or_stored(erp: ErpClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    store = SessionStore()
    client, _ = make_client(erp, _credits_then_answer(), sessions=store)
    client.post("/api/chat", json={"message": "credits?"}, headers=auth())
    assert "token-alice" not in caplog.text
    assert all("token-alice" not in repr(s) for s in store._sessions.values())


def test_pages_and_security_headers(erp: ErpClient) -> None:
    client, _ = make_client(erp, [])
    page = client.get("/")
    assert page.status_code == 200 and b"Fusion Assistant" in page.data
    assert b"<script>" not in page.data  # no inline script: the CSP forbids it
    csp = page.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert page.headers["Cache-Control"] == "no-store"
    assert client.get("/static/chat.js").status_code == 200
    assert client.get("/static/../app.py").status_code == 404
    assert client.get("/static/secret.txt").status_code == 404
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_ui_script_never_uses_innerhtml_or_storage() -> None:
    from pathlib import Path

    import fusion_agent.web.app as web_app
    js = (Path(web_app.__file__).parent / "static" / "chat.js").read_text()
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "localStorage",
                      "sessionStorage", "document.cookie", "eval("):
        assert forbidden not in js, forbidden


def test_session_store_expires_and_bounds_memory() -> None:
    now = [0.0]
    store = SessionStore(ttl_seconds=10, max_sessions=2, clock=lambda: now[0])
    owner = store.owner_of("t")
    first = store.get_or_create(None, owner)
    now[0] = 11
    assert store.get_or_create(first.id, owner).id != first.id  # expired
    for _ in range(5):
        now[0] += 1
        store.get_or_create(None, owner)
    assert len(store) <= 2


def test_notice_claims_a_fusion_record_only_when_a_lookup_worked(erp: ErpClient) -> None:
    worked, _ = make_client(erp, _credits_then_answer())
    ok = worked.post("/api/chat", json={"message": "credits?"}, headers=auth()).get_json()
    assert "From your Fusion record" in ok["notice"]

    ask = _credits_then_answer()[0]
    failed, _ = make_client(erp, [ask, _say("I could not look that up.")])
    bad = failed.post("/api/chat", json={"message": "credits?"},
                      headers=auth("token-staff")).get_json()     # signed in, but not a student
    assert bad["tools_used"] == ["get_credit_summary"]       # it was tried...
    assert "From your Fusion record" not in bad["notice"]    # ...but nothing was found


def test_a_late_reply_never_reaches_the_next_person_on_the_same_browser() -> None:
    """Sign-out and New chat must drop a reply that is still on its way."""
    import shutil
    import subprocess
    from pathlib import Path

    import fusion_agent.web.app as web_app
    js = Path(web_app.__file__).parent / "static" / "chat.js"
    text = js.read_text()
    assert "generation" in text and "abort()" in text          # always checked
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the browser race was checked by reading only")
    harness = Path(__file__).parent / "js" / "stale_reply.js"
    done = subprocess.run([node, str(harness), str(js)], capture_output=True, text=True,
                          timeout=30, check=False)
    assert done.stdout.strip() == "OK", done.stdout + done.stderr
