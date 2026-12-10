"""Gemini adapter over the plain REST API (no vendor SDK).

Request/response shapes follow Google's function-calling guide. The API key is
sent in a header, kept out of `repr`, and never placed in an exception.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import requests

from fusion_agent.llm.base import LlmError, LlmTurn, Message, ToolCall
from fusion_agent.llm.http import MAX_BODY, error_text, post_json

log = logging.getLogger("fusion_agent.llm")

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_MAX_BODY = MAX_BODY
_DROPPED_SCHEMA_KEYS = frozenset({"additionalProperties", "$schema"})


def _clean_schema(node: Any) -> Any:
    """Gemini accepts an OpenAPI subset, so drop the JSON-Schema-only keys."""
    if isinstance(node, dict):
        return {k: _clean_schema(v) for k, v in node.items() if k not in _DROPPED_SCHEMA_KEYS}
    if isinstance(node, list):
        return [_clean_schema(v) for v in node]
    return node


def _tool_block(tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        decl: dict[str, Any] = {"name": tool["name"], "description": tool["description"]}
        schema = _clean_schema(tool.get("input_schema") or {})
        if schema.get("properties"):  # a no-argument function omits `parameters`
            decl["parameters"] = schema
        declarations.append(decl)
    return [{"functionDeclarations": declarations}] if declarations else []


def _to_contents(messages: Sequence[Message]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            contents.append({"role": "user", "parts": [{"text": m.text}]})
        elif m.role == "assistant":
            if m.raw:
                parts = list(m.raw)
            else:
                parts = [{"text": m.text}] if m.text else []
                for call in m.tool_calls:
                    fc: dict[str, Any] = {"name": call.name, "args": call.args}
                    if call.id:
                        fc["id"] = call.id
                    parts.append({"functionCall": fc})
            contents.append({"role": "model", "parts": parts})
        else:  # tool results go back as a user turn
            parts = []
            for outcome in m.outcomes:
                fr: dict[str, Any] = {"name": outcome.call.name, "response": outcome.payload}
                if outcome.call.id:
                    fr["id"] = outcome.call.id
                parts.append({"functionResponse": fr})
            contents.append({"role": "user", "parts": parts})
    return contents


class GeminiClient:
    def __init__(self, api_key: str, model: str, *, timeout: float = 30.0,
                 max_retries: int = 1, base_url: str = DEFAULT_BASE_URL,
                 session: requests.Session | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 temperature: float = 0.2, max_output_tokens: int = 1024):
        if not api_key:
            raise ValueError("A Gemini API key is required.")
        if not _MODEL_RE.match(model):
            raise ValueError("Model name has unexpected characters.")
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/models/{model}:generateContent"
        self._timeout = timeout
        self._retries = max_retries
        self._session = session or requests.Session()
        self._sleep = sleep
        self._generation = {"temperature": temperature, "maxOutputTokens": max_output_tokens}

    def __repr__(self) -> str:
        return f"GeminiClient(url={self._url!r})"

    def generate(self, *, system: str, messages: Sequence[Message],
                 tools: Sequence[dict[str, Any]]) -> LlmTurn:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": _to_contents(messages),
            "generationConfig": self._generation,
        }
        tool_block = _tool_block(tools)
        if tool_block:
            body["tools"] = tool_block

        last: LlmError | None = None
        for attempt in range(self._retries + 1):
            if attempt:
                self._sleep(min(1.0 * attempt, 3.0))
            try:
                return self._parse(self._post(body))
            except LlmError as exc:
                last = exc
                if exc.kind not in ("rate_limited", "unavailable"):
                    raise
                log.warning("llm.retryable kind=%s attempt=%d detail=%s",
                            exc.kind, attempt + 1, exc)
        assert last is not None
        raise last

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        status, raw = post_json(self._session, self._url, headers, body, self._timeout,
                                what="model service")
        if status == 200:
            try:
                data = json.loads(raw)
            except ValueError:
                raise LlmError("bad_response", "Model did not return JSON.") from None
            if not isinstance(data, dict):
                raise LlmError("bad_response", "Unexpected model response.")
            return data

        detail = error_text(raw)     # used to classify only; never shown or logged
        if status in (401, 403) or (status == 400 and "api key" in detail.lower()):
            raise LlmError("auth", "The model API key was rejected.")
        if status == 429:
            raise LlmError("rate_limited", "The model service is rate limiting requests.")
        if status >= 500:
            raise LlmError("unavailable", f"Model service error {status}.")
        raise LlmError("bad_request", f"Model rejected the request ({status}).")

    @staticmethod
    def _parse(data: dict[str, Any]) -> LlmTurn:
        candidates = data.get("candidates") or []
        if not isinstance(candidates, list) or (
                candidates and not isinstance(candidates[0], dict)):
            raise LlmError("bad_response", "The model's answer had an unexpected shape.")
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise LlmError("blocked" if reason else "bad_response",
                           f"No answer from the model ({reason or 'empty'}).")
        candidate = candidates[0]
        content = candidate.get("content") or {}
        parts = content.get("parts") if isinstance(content, dict) else None
        if parts is not None and not isinstance(parts, list):
            raise LlmError("bad_response", "The model's answer had an unexpected shape.")
        parts = parts or []
        if not parts:
            finish = candidate.get("finishReason", "")
            kind = "blocked" if finish in ("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT") \
                else "bad_response"
            raise LlmError(kind, f"The model returned no content ({finish or 'empty'}).")

        text = "".join(p["text"] for p in parts
                       if isinstance(p, dict) and isinstance(p.get("text"), str)
                       and not p.get("thought"))
        calls = []
        for p in parts:
            fc = p.get("functionCall") if isinstance(p, dict) else None
            if isinstance(fc, dict) and isinstance(fc.get("name"), str):
                args = fc.get("args")
                if args is None:
                    args = {}
                if not isinstance(args, dict):
                    raise LlmError("bad_response",
                                   "A tool call from the model had unreadable arguments.")
                call_id = fc.get("id")
                calls.append(ToolCall(name=fc["name"], args=args,
                                      id=call_id if isinstance(call_id, str) else None))
        return LlmTurn(text=text, tool_calls=tuple(calls), raw=parts)
