"""The web service: one chat endpoint in front of the agent.

Auth is the user's own Fusion token, sent as `Authorization: Token <key>` on
every request, exactly as the ERP client does. The service never stores it and
never logs it. Embedded inside the ERP front end the same endpoint works
unchanged, because the front end already holds that token.
"""
from __future__ import annotations

import logging
import secrets
import time
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from fusion_agent.agent import Agent
from fusion_agent.agent.verify import notice_for
from fusion_agent.erp import ErpAuthError, ErpClient, ErpError, ErpUnavailable
from fusion_agent.tools import ToolContext, ToolRegistry
from fusion_agent.tools.account import ME_PATH
from fusion_agent.tools.digest import build_digest
from fusion_agent.web.sessions import (
    ConcurrencyGate,
    RateLimiter,
    ResultCache,
    SessionStore,
    VerifiedCache,
)

log = logging.getLogger("fusion_agent.web")
STATIC = Path(__file__).parent / "static"
MAX_BODY_BYTES = 16 * 1024
MAX_MESSAGE_CHARS = 4000
MAX_ACTIVE_QUESTIONS = 6      # fewer than the 8 worker threads, so health checks always get in
QUESTION_SECONDS = 90         # one deadline for the whole question
VERIFY_SECONDS = 60           # how long a token Fusion accepted is trusted without asking again
FAILED_SIGN_INS_PER_MINUTE = 10
DIGEST_CACHE_SECONDS = 30     # repeated clicks reuse one answer instead of re-reading Fusion

_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _error(status: int, code: str, message: str, **extra: Any) -> tuple[Response, int]:
    return jsonify({"error": code, "message": message, **extra}), status


def _token_from(header: str) -> str:
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "token" else ""


def create_app(*, erp: ErpClient, agent: Agent, registry: ToolRegistry | None = None,
               sessions: SessionStore | None = None,
               limiter: RateLimiter | None = None,
               max_active: int = MAX_ACTIVE_QUESTIONS,
               question_seconds: float = QUESTION_SECONDS,
               verified: VerifiedCache | None = None,
               failures: RateLimiter | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES
    store = sessions if sessions is not None else SessionStore()
    rate = limiter if limiter is not None else RateLimiter()
    known_good = verified if verified is not None else VerifiedCache(VERIFY_SECONDS)
    bad_sign_ins = failures if failures is not None else RateLimiter(FAILED_SIGN_INS_PER_MINUTE)
    gate = ConcurrencyGate(max_active)
    digests = ResultCache(DIGEST_CACHE_SECONDS)

    @app.before_request
    def tag_request() -> None:
        g.request_id = secrets.token_hex(4)

    @app.after_request
    def harden(response: Response) -> Response:
        response.headers["X-Request-ID"] = g.get("request_id", "-")
        response.headers["Content-Security-Policy"] = _CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index() -> Response:
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name: str) -> Response:
        if name not in {"chat.js", "chat.css"}:
            return Response("Not found", 404)
        return send_from_directory(STATIC, name)

    @app.get("/healthz")
    def healthz() -> Response:
        """Liveness only: the process is up and can answer. See /readyz for dependencies."""
        return jsonify({"status": "ok"})

    @app.get("/readyz")
    def readyz() -> tuple[Response, int]:
        """Can this instance do useful work? Checks that the ERP answers; the model is not
        called here because that would cost a request every time a probe runs."""
        erp_ok = erp.reachable()
        body = {"status": "ready" if erp_ok else "not_ready", "erp": erp_ok,
                "model": "not checked", "active_questions": gate.active,
                "conversations": len(store)}
        return jsonify(body), 200 if erp_ok else 503

    def _check_token(token: str, owner: str, address: str) -> tuple[Response, int] | None:
        """Ask Fusion whether the token is good before any model time is spent on it."""
        if known_good.fresh(owner):
            return None
        try:
            erp.get_json(ME_PATH, token)
        except ErpAuthError:
            bad_sign_ins.hit(address)
            known_good.forget(owner)
            store.drop_owner(owner)     # a dead token must not keep reading its old answers
            return _error(401, "session_expired",
                          "Your Fusion session has expired. Please sign in to Fusion again.")
        except ErpUnavailable:
            return _error(503, "erp_unavailable",
                          "Fusion is not responding right now. Please try again shortly.")
        except ErpError:
            pass        # signed in, but this account lacks that page: still a valid token
        known_good.mark(owner)
        return None

    def _door(token: str) -> tuple[str | None, tuple[Response, int] | None]:
        """Everything that must hold before any work is done for a token: not locked out for
        failed sign-ins, accepted by Fusion, and inside its request quota."""
        address = request.remote_addr or "-"
        pause = bad_sign_ins.blocked(address)
        if pause:
            response, status = _error(429, "rate_limited",
                                      "Too many failed sign-ins. Please wait a minute.",
                                      retry_after_seconds=int(pause) + 1)
            response.headers["Retry-After"] = str(int(pause) + 1)
            return None, (response, status)
        owner = store.owner_of(token)
        refused = _check_token(token, owner, address)
        if refused is not None:
            return None, refused
        wait = rate.check(owner)
        if wait:
            response, status = _error(429, "rate_limited",
                                      "You're sending messages too quickly. Please wait.",
                                      retry_after_seconds=int(wait) + 1)
            response.headers["Retry-After"] = str(int(wait) + 1)
            return None, (response, status)
        return owner, None

    @app.post("/api/digest")
    def digest() -> tuple[Response, int] | Response:
        """What needs this student's attention. Built from fixed templates, not by a model."""
        token = _token_from(request.headers.get("Authorization", ""))
        if not token:
            return _error(401, "missing_token", "Send your Fusion token as "
                          "'Authorization: Token <key>'.")
        owner, refused = _door(token)
        if refused is not None:
            return refused
        assert owner is not None
        cached = digests.get(owner)
        if cached is not None:
            return jsonify(cached)
        if not gate.try_enter():
            response, status = _error(503, "busy", "The assistant is busy right now. "
                                      "Please try again in a few seconds.")
            response.headers["Retry-After"] = "5"
            return response, status
        try:
            result = build_digest(ToolContext(erp=erp, token=token))
        finally:
            gate.leave()
        if result.auth_failed:
            known_good.forget(owner)
            store.drop_owner(owner)
            digests.drop(owner)
            return _error(401, "session_expired",
                          "Your Fusion session has expired. Please sign in to Fusion again.")
        body = result.as_dict()
        body["notice"] = "From your Fusion record. Check Fusion for official information."
        digests.put(owner, body)
        return jsonify(body)

    @app.post("/api/chat")
    def chat() -> tuple[Response, int] | Response:
        token = _token_from(request.headers.get("Authorization", ""))
        if not token:
            return _error(401, "missing_token", "Send your Fusion token as "
                          "'Authorization: Token <key>'.")
        raw = request.get_json(silent=True)
        body: dict[str, Any] = raw if isinstance(raw, dict) else {}
        message = body.get("message")
        if not isinstance(message, str) or not message.strip():
            return _error(400, "invalid_message", "Send JSON like {\"message\": \"...\"}.")
        if len(message) > MAX_MESSAGE_CHARS:
            return _error(413, "message_too_long", "That message is too long.")
        session_id = body.get("session_id")
        if session_id is not None and not isinstance(session_id, str):
            return _error(400, "invalid_session", "session_id must be text.")

        owner, refused = _door(token)
        if refused is not None:
            return refused
        assert owner is not None
        if not gate.try_enter():
            response, status = _error(503, "busy", "The assistant is busy right now. "
                                      "Please try again in a few seconds.")
            response.headers["Retry-After"] = "5"
            return response, status
        request_id = g.request_id
        started = time.monotonic()
        try:
            session = store.get_or_create(session_id, owner)
            if not session.lock.acquire(blocking=False):   # never park a thread behind a lock
                return _error(409, "still_answering",
                              "I'm still answering your last question. Please wait for it.")
            try:
                session.pending = None  # a new message cancels any unconfirmed proposal
                outcome = agent.respond(ToolContext(erp=erp, token=token), session.history,
                                        message, deadline_seconds=question_seconds)
                session.history = list(outcome.messages)
                entry = (store.set_pending(session, outcome.pending)
                         if outcome.pending is not None else None)
            finally:
                session.lock.release()
        finally:
            gate.leave()
        if outcome.auth_failed:         # Fusion said no mid-question: forget this token's past
            known_good.forget(owner)
            store.drop_owner(owner)
        log.info("chat req=%s who=%s stopped=%s tools=%s ms=%d", request_id, owner[:8],
                 outcome.stopped, ",".join(outcome.tools_used) or "-",
                 int((time.monotonic() - started) * 1000))
        reply: dict[str, Any] = {
            "reply": outcome.reply, "session_id": session.id,
            "tools_used": list(outcome.tools_used), "stopped": outcome.stopped,
            "request_id": request_id,
            "notice": notice_for(outcome.tools_ok, outcome.unverified)}
        if entry is not None:
            reply["pending"] = {"id": entry.id, "summary": entry.action.summary}
        return jsonify(reply)

    def _owned_session() -> tuple[str, Any, dict[str, Any], tuple[Response, int] | None]:
        nobody: Any = None
        token = _token_from(request.headers.get("Authorization", ""))
        if not token:
            return "", nobody, {}, _error(401, "missing_token", "Send your Fusion token.")
        raw = request.get_json(silent=True)
        body: dict[str, Any] = raw if isinstance(raw, dict) else {}
        sid, action_id = body.get("session_id"), body.get("action_id")
        if not isinstance(sid, str) or not isinstance(action_id, str):
            return "", nobody, {}, _error(400, "invalid_request",
                                          "Send session_id and action_id.")
        found = store.find(sid, store.owner_of(token))
        if found is None:
            return "", nobody, {}, _error(404, "no_such_action",
                                          "That request has expired. Ask again.")
        return token, found, body, None

    @app.post("/api/confirm")
    def confirm() -> tuple[Response, int] | Response:
        """The only road to a change in Fusion, and only a person's click gets here."""
        token, session, body, problem = _owned_session()
        if problem is not None:
            return problem
        with session.lock:
            action = store.take_pending(session, body["action_id"])
        if action is None:
            return _error(404, "no_such_action",
                          "That request has expired or was already used. Ask again.")
        if registry is None or not registry.has_actions:
            return _error(403, "actions_disabled", "Changes are switched off on this server.")
        started = time.monotonic()
        result = registry.execute_action(action.executor, ToolContext(erp=erp, token=token),
                                         dict(action.args))
        log.info("action req=%s who=%s name=%s ok=%s error=%s ms=%d", g.request_id,
                 store.owner_of(token)[:8], action.executor, result.ok, result.error, int((time.monotonic() - started) * 1000))
        if result.ok:
            return jsonify({"ok": True, "message": "Done. Your request was submitted."})
        unsure = result.error == "erp_unavailable"
        message = ("Fusion didn't answer, so I can't tell whether it went through. Please check "
                   "in Fusion before trying again." if unsure else result.message)
        return jsonify({"ok": False, "error": result.error, "message": message})

    @app.post("/api/cancel")
    def cancel() -> tuple[Response, int] | Response:
        _token, session, body, problem = _owned_session()
        if problem is not None:
            return problem
        with session.lock:
            store.take_pending(session, body["action_id"])
        return jsonify({"ok": True, "message": "Cancelled. Nothing was sent."})

    @app.post("/api/reset")
    def reset() -> tuple[Response, int] | Response:
        token = _token_from(request.headers.get("Authorization", ""))
        if not token:
            return _error(401, "missing_token", "Send your Fusion token.")
        body = request.get_json(silent=True)
        sid = body.get("session_id") if isinstance(body, dict) else None
        if isinstance(sid, str):
            store.drop(sid, store.owner_of(token))
        return jsonify({"ok": True})

    @app.errorhandler(413)
    def too_big(_exc: Exception) -> tuple[Response, int]:
        return _error(413, "message_too_long", "That request is too large.")

    @app.errorhandler(HTTPException)
    def http_problem(exc: HTTPException) -> tuple[Response, int]:
        code = exc.code or 500
        return _error(code, "http_error", exc.name)

    @app.errorhandler(Exception)
    def unexpected(exc: Exception) -> tuple[Response, int]:
        # Type only: never the message or the request, which could hold the token.
        log.error("unhandled req=%s type=%s", g.get("request_id", "-"), type(exc).__name__)
        return _error(500, "server_error", "Something went wrong on my side.")

    return app
