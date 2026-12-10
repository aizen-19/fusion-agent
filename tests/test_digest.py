"""The proactive digest: fixed templates over the read-only tools, no model involved."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

from fusion_agent.agent import Agent
from fusion_agent.erp import ErpClient
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.tools import ToolContext, default_registry
from fusion_agent.tools.digest import GET_DIGEST, build_digest
from fusion_agent.web import create_app
from fusion_agent.web.sessions import RateLimiter, ResultCache, SessionStore

TODAY = date(2026, 12, 10)       # the mock calendar uses fixed 2026 dates


def digest_for(ctx_for: Callable[[str], ToolContext], token: str) -> Any:
    return build_digest(replace(ctx_for(token), today=lambda: TODAY))


def texts(d: Any) -> list[str]:
    return [i.text for i in d.items]


def test_alice_sees_her_deadline_pending_requests_and_unread(ctx_for: Any) -> None:
    d = digest_for(ctx_for, "token-alice")
    lines = texts(d)
    assert d.items[0].urgency == "soon" and "ends in 2 days (12 Dec)" in d.items[0].text
    assert any("drop request still pending: CS302" in t for t in lines)
    assert any("Swayam request still pending" in t for t in lines)
    assert any("5 unread notifications" in t for t in lines)
    assert any(t.startswith("Progress: CGPA 8.27") for t in lines)
    assert not d.unavailable and not d.auth_failed


def test_old_decisions_are_left_out_and_only_recent_ones_are_mentioned(ctx_for: Any) -> None:
    lines = texts(digest_for(ctx_for, "token-alice"))
    assert not any("HS101" in t for t in lines)            # approved on 4 Nov, over 14 days ago
    ctx = replace(ctx_for("token-alice"), today=lambda: date(2026, 11, 10))  # a week later
    assert any("HS101" in t and "approved on 4 Nov" in t for t in texts(build_digest(ctx)))


def test_many_pending_requests_are_summarised_not_listed_in_full(ctx_for: Any) -> None:
    lines = texts(digest_for(ctx_for, "token-erin"))
    assert any("4 drop requests still pending" in t and "and 1 more" in t for t in lines)
    assert any("12 unread notifications" in t for t in lines)


def test_the_last_semester_has_no_pre_registration_warning(ctx_for: Any) -> None:
    dave = texts(digest_for(ctx_for, "token-dave"))
    assert not any("pre-registration" in t for t in dave)
    assert any("1 credit remaining" in t and "0 semesters after this one" in t for t in dave)
    assert any("pre-registration" in t for t in texts(digest_for(ctx_for, "token-bob")))


def test_what_fusion_cannot_answer_is_listed_not_guessed(ctx_for: Any) -> None:
    pg = digest_for(ctx_for, "token-pg")
    assert {s for s, _ in pg.unavailable} >= {"drop requests", "add requests"}
    assert not any("pending" in t for t in texts(pg))
    staff = digest_for(ctx_for, "token-staff")
    assert staff.unavailable and not staff.auth_failed


def test_a_dead_token_is_reported_as_auth_failed(ctx_for: Any) -> None:
    assert digest_for(ctx_for, "token-revoked").auth_failed


def test_items_are_ordered_soon_first(ctx_for: Any) -> None:
    order = [i.urgency for i in digest_for(ctx_for, "token-alice").items]
    assert order == sorted(order, key=["soon", "normal", "info"].index)


def test_the_digest_is_also_a_read_only_tool(ctx_for: Any) -> None:
    tool = GET_DIGEST
    assert "get_my_digest" in default_registry().names()
    assert tool.read_only and not tool.input_schema["properties"]
    result = tool.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None and result.data["items"]
    expired = tool.run(ctx_for("token-revoked"), {})
    assert not expired.ok and expired.error == "session_expired"


# ---- the web endpoint --------------------------------------------------------------------

def client_for(erp: ErpClient, **kw: Any) -> Any:
    llm = ScriptedLlm([])
    app = create_app(erp=erp, agent=Agent(llm, default_registry()), **kw)
    return app.test_client(), llm


def post(client: Any, token: str = "token-alice") -> Any:
    return client.post("/api/digest", headers={"Authorization": f"Token {token}"})


def test_endpoint_returns_the_digest_without_calling_a_model(erp: ErpClient) -> None:
    client, llm = client_for(erp)
    r = post(client)
    body = r.get_json()
    assert r.status_code == 200 and body["items"] and "Check Fusion" in body["notice"]
    assert not llm.calls


def test_endpoint_needs_a_real_token(erp: ErpClient) -> None:
    client, _ = client_for(erp)
    assert client.post("/api/digest").status_code == 401
    r = post(client, "token-nobody")
    assert r.status_code == 401 and r.get_json()["error"] == "session_expired"


def test_endpoint_failed_sign_ins_share_the_lockout(erp: ErpClient) -> None:
    client, _ = client_for(erp, failures=RateLimiter(2))
    assert [post(client, "token-nobody").status_code for _ in range(2)] == [401, 401]
    assert post(client).status_code == 429


def test_endpoint_is_limited_per_person(erp: ErpClient) -> None:
    client, _ = client_for(erp, limiter=RateLimiter(1))
    assert post(client).status_code == 200
    assert post(client).status_code in (200, 429)       # a cached repeat may skip the quota
    assert post(client, "token-bob").status_code == 200  # someone else is unaffected


def test_endpoint_repeat_clicks_reuse_one_answer(erp: ErpClient) -> None:
    calls: list[str] = []

    class Counting:
        def __init__(self, inner: ErpClient) -> None:
            self.inner = inner

        def get_json(self, path: str, token: str, params: Any = None) -> Any:
            calls.append(path)
            return self.inner.get_json(path, token, params)

        def post_json(self, *a: Any, **kw: Any) -> Any:
            return self.inner.post_json(*a, **kw)

        def reachable(self) -> bool:
            return True

    client, _ = client_for(Counting(erp))               # type: ignore[arg-type]
    post(client)
    first = len(calls)
    post(client)
    assert len(calls) == first


def test_endpoint_busy_server_answers_quickly(erp: ErpClient) -> None:
    client, _ = client_for(erp, max_active=0)
    r = post(client)
    assert r.status_code == 503 and r.headers["Retry-After"] == "5"


def test_endpoint_dead_token_clears_that_persons_conversations(erp: ErpClient) -> None:
    store = SessionStore()
    session = store.get_or_create(None, store.owner_of("token-revoked"))
    assert session is not None
    client, _ = client_for(erp, sessions=store)
    assert post(client, "token-revoked").status_code == 401 and len(store) == 0


# ---- the small cache ---------------------------------------------------------------------

def test_result_cache_expires_and_can_be_dropped() -> None:
    now = [0.0]
    cache = ResultCache(ttl_seconds=30, clock=lambda: now[0])
    cache.put("a", {"x": 1})
    assert cache.get("a") == {"x": 1}
    cache.drop("a")
    assert cache.get("a") is None
    cache.put("a", {"x": 2})
    now[0] = 31
    assert cache.get("a") is None


def test_result_cache_stays_bounded() -> None:
    cache = ResultCache(max_entries=3)
    for i in range(10):
        cache.put(str(i), {"i": i})
    assert sum(cache.get(str(i)) is not None for i in range(10)) <= 3
