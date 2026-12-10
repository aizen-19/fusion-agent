"""Findings from the independent review (Dec 2026): who may use the model, how much work one
server takes on, what a dead token leaves behind, and cookies shared between students."""
from __future__ import annotations

import http.server
import threading
from collections.abc import Callable, Sequence
from typing import Any

from flask.testing import FlaskClient

from fusion_agent.agent import Agent
from fusion_agent.config import Settings
from fusion_agent.erp import ErpAuthError, ErpClient
from fusion_agent.llm import LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.tools import default_registry
from fusion_agent.web import create_app
from fusion_agent.web.sessions import RateLimiter, SessionStore, VerifiedCache

Step = Callable[[Sequence[Message]], LlmTurn]


def say(text: str) -> Step:
    return lambda _m: LlmTurn(text=text)


def call_credits(_m: Sequence[Message]) -> LlmTurn:
    return LlmTurn(text="", tool_calls=(ToolCall("get_credit_summary", {}, "c1"),))


def auth(token: str = "token-alice") -> dict[str, str]:
    return {"Authorization": f"Token {token}"}


def build(erp: Any, steps: list[Step], **kw: Any) -> tuple[FlaskClient, ScriptedLlm]:
    llm = ScriptedLlm(steps)
    app = create_app(erp=erp, agent=Agent(llm, default_registry()), **kw)
    return app.test_client(), llm


def chat(client: FlaskClient, token: str = "token-alice", **body: Any) -> Any:
    return client.post("/api/chat", json={"message": "hi", **body}, headers=auth(token))


# ---- who may use the model ---------------------------------------------------------------

def test_a_made_up_token_never_reaches_the_model(erp: ErpClient) -> None:
    client, llm = build(erp, [say("never")])
    r = chat(client, "token-nobody")
    assert r.status_code == 401 and r.get_json()["error"] == "session_expired"
    assert not llm.calls


def test_repeated_failed_sign_ins_from_one_address_are_slowed_down(erp: ErpClient) -> None:
    client, llm = build(erp, [say("ok")], failures=RateLimiter(2))
    assert [chat(client, "token-nobody").status_code for _ in range(2)] == [401, 401]
    r = chat(client, "token-alice")             # even a good token waits its turn
    assert r.status_code == 429 and r.headers["Retry-After"]
    assert not llm.calls


class CountingErp:
    """Wraps a real client and counts calls to one path."""
    def __init__(self, inner: ErpClient) -> None:
        self.inner, self.me_calls = inner, 0

    def get_json(self, path: str, token: str, params: Any = None) -> Any:
        if path == "/api/auth/me":
            self.me_calls += 1
        return self.inner.get_json(path, token, params)

    def post_json(self, *a: Any, **kw: Any) -> Any:
        return self.inner.post_json(*a, **kw)

    def reachable(self) -> bool:
        return self.inner.reachable()


def test_a_token_fusion_accepted_is_not_rechecked_on_every_message(erp: ErpClient) -> None:
    counting = CountingErp(erp)
    client, _ = build(counting, [say("a"), say("b"), say("c")])
    for _ in range(3):
        assert chat(client).status_code == 200
    assert counting.me_calls == 1


def test_the_cache_expires() -> None:
    now = [0.0]
    cache = VerifiedCache(ttl_seconds=60, clock=lambda: now[0])
    cache.mark("o")
    assert cache.fresh("o")
    now[0] = 61
    assert not cache.fresh("o")


def test_a_dead_token_loses_its_old_conversations(erp: ErpClient) -> None:
    store = SessionStore()
    owner = store.owner_of("token-revoked")
    session = store.get_or_create(None, owner)
    session.history = [Message(role="user", text="my grades were 8.27")]
    client, llm = build(erp, [say("never")], sessions=store)
    r = chat(client, "token-revoked", session_id=session.id)
    assert r.status_code == 401 and len(store) == 0 and not llm.calls


class RevokedMidWayErp:
    """Accepts the sign-in check, then Fusion says the token is dead."""
    def get_json(self, path: str, token: str, params: Any = None) -> Any:
        if path == "/api/auth/me":
            return {"name": "x"}
        raise ErpAuthError("dead", status=401)

    def post_json(self, *a: Any, **kw: Any) -> Any:
        raise ErpAuthError("dead", status=401)

    def reachable(self) -> bool:
        return True


def test_fusion_refusing_mid_question_clears_that_tokens_history() -> None:
    store, cache = SessionStore(), VerifiedCache()
    client, _ = build(RevokedMidWayErp(), [call_credits, say("sign in again")],
                      sessions=store, verified=cache)
    assert chat(client).status_code == 200
    assert len(store) == 0 and not cache.fresh(store.owner_of("token-alice"))


# ---- how much work one server takes on ---------------------------------------------------

def test_too_many_questions_at_once_get_a_quick_busy_answer(erp: ErpClient) -> None:
    client, llm = build(erp, [say("never")], max_active=0)
    r = chat(client)
    assert r.status_code == 503 and r.get_json()["error"] == "busy"
    assert r.headers["Retry-After"] == "5" and not llm.calls


def test_a_second_message_in_the_same_conversation_does_not_park_a_thread(
        erp: ErpClient) -> None:
    store = SessionStore()
    client, _ = build(erp, [say("one"), say("two")], sessions=store)
    first = chat(client).get_json()
    held = store.find(first["session_id"], store.owner_of("token-alice"))
    assert held is not None
    with held.lock:                              # the first question is "still running"
        r = chat(client, session_id=first["session_id"])
    assert r.status_code == 409 and r.get_json()["error"] == "still_answering"
    assert chat(client, session_id=first["session_id"]).status_code == 200


def test_one_deadline_covers_the_whole_question(erp: ErpClient) -> None:
    client, llm = build(erp, [say("never")], question_seconds=0)
    body = chat(client).get_json()
    assert body["stopped"] == "timeout" and "too long" in body["reply"]
    assert not llm.calls


def test_the_gate_is_released_after_each_question(erp: ErpClient) -> None:
    client, _ = build(erp, [say("a"), say("b"), say("c")], max_active=1)
    assert [chat(client).status_code for _ in range(3)] == [200, 200, 200]


def test_readiness_reports_the_erp_and_liveness_does_not(erp: ErpClient,
                                                         mock_base_url: str) -> None:
    client, _ = build(erp, [])
    ready = client.get("/readyz")
    assert ready.status_code == 200 and ready.get_json()["erp"] is True
    down = ErpClient(Settings(erp_base_url="http://127.0.0.1:9", erp_timeout_seconds=1,
                              erp_max_retries=0, erp_max_response_bytes=1000,
                              allow_insecure_http=True))
    app = create_app(erp=down, agent=Agent(ScriptedLlm([]), default_registry()))
    c = app.test_client()
    assert c.get("/readyz").status_code == 503 and c.get("/healthz").status_code == 200


# ---- the rate limiter's memory -----------------------------------------------------------

def test_idle_callers_are_forgotten_and_the_table_has_a_hard_cap() -> None:
    now = [0.0]
    limiter = RateLimiter(limit=5, window_seconds=60, clock=lambda: now[0], max_keys=10)
    for i in range(8):
        limiter.check(f"user{i}")
    now[0] = 120                                  # everyone has gone quiet
    limiter.check("someone-new")
    assert len(limiter) == 1
    for i in range(200):                          # a flood of different callers
        limiter.check(f"flood{i}")
    assert len(limiter) <= 10


def test_blocked_does_not_count_and_hit_does() -> None:
    limiter = RateLimiter(limit=2, window_seconds=60, clock=lambda: 0.0)
    assert limiter.blocked("a") == 0 and limiter.blocked("a") == 0
    limiter.hit("a")
    limiter.hit("a")
    assert limiter.blocked("a") > 0


# ---- cookies must not travel between students --------------------------------------------

def test_a_cookie_set_for_one_request_is_never_sent_with_the_next() -> None:
    seen: list[str | None] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.headers.get("Cookie"))
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Set-Cookie", "sessionid=student-one-secret; Path=/")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = ErpClient(Settings(erp_base_url=f"http://127.0.0.1:{server.server_port}",
                                    erp_timeout_seconds=5, erp_max_retries=0,
                                    erp_max_response_bytes=10_000, allow_insecure_http=True))
        client.get_json("/a", "token-one")
        client.get_json("/b", "token-two")
    finally:
        server.shutdown()
    assert seen == [None, None]


def test_a_deadline_that_has_just_been_reached_counts_as_passed() -> None:
    """Windows' clock only ticks about every 15 ms, so 'now' can equal the deadline exactly."""
    import time as real_time
    from unittest import mock

    from fusion_agent.tools.base import ToolContext
    llm = ScriptedLlm([say("never")])
    agent = Agent(llm, default_registry())
    with mock.patch.object(real_time, "monotonic", return_value=1000.0):
        outcome = agent.respond(ToolContext(erp=None, token="t"),  # type: ignore[arg-type]
                                [], "hi", deadline_seconds=0)
    assert outcome.stopped == "timeout" and not llm.calls
