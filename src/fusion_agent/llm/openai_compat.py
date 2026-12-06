"""Adapter for any server that speaks the OpenAI "chat completions" API.

That is what Ollama (`http://127.0.0.1:11434/v1`) and vLLM expose, so a local open model can
replace Gemini by changing settings only. Nothing leaves the machine unless the base URL points
elsewhere. The optional API key is sent as a bearer header, kept out of `repr`, and never placed
in an exception.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit

import requests

from fusion_agent.llm.base import LlmError, LlmTurn, Message, ToolCall

log = logging.getLogger("fusion_agent.llm")

_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")
_MAX_BODY = 2_000_000
_LOCAL = frozenset({"127.0.0.1", "localhost", "::1"})


def _tool_block(tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    block = []
    for tool in tools:
        schema = tool.get("input_schema") or {"type": "object", "properties": {}}
        block.append({"type": "function", "function": {
            "name": tool["name"], "description": tool["description"], "parameters": schema}})
    return block


def _to_messages(system: str, messages: Sequence[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    pending: list[str] = []          # ids of the last assistant turn's calls, in order
    counter = 0
    for m in messages:
        if m.role == "user":
            out.append({"role": "user", "content": m.text})
        elif m.role == "assistant":
            pending = []
            calls = []
            for call in m.tool_calls:
                counter += 1
                call_id = call.id or f"call_{counter}"
                pending.append(call_id)
                calls.append({"id": call_id, "type": "function", "function": {
                    "name": call.name, "arguments": json.dumps(call.args)}})
            entry: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if calls:
                entry["tool_calls"] = calls
            out.append(entry)
        else:
            for i, outcome in enumerate(m.outcomes):
                call_id = outcome.call.id or (pending[i] if i < len(pending) else f"call_{i}")
                out.append({"role": "tool", "tool_call_id": call_id,
                            "content": json.dumps(outcome.payload)})
    return out


def _error_text(response: requests.Response) -> str:
    try:
        err = response.json().get("error", {})
        text = err.get("message", "") if isinstance(err, dict) else str(err)
        return " ".join(str(text).split())[:200]
    except (ValueError, AttributeError):
        return ""


class OpenAiCompatClient:
    def __init__(self, base_url: str, model: str, *, api_key: str = "",
                 timeout: float = 60.0, max_retries: int = 1,
                 session: requests.Session | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 temperature: float = 0.2, max_output_tokens: int = 1024):
        parts = urlsplit(base_url.strip())
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host:
            raise ValueError("LLM_BASE_URL must be an http(s) address.")
        if parts.scheme == "http" and host not in _LOCAL:
            raise ValueError("LLM_BASE_URL must use https unless it is this computer.")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("LLM_BASE_URL must not contain credentials, a query or a fragment.")
        if not _MODEL_RE.match(model):
            raise ValueError("Model name has unexpected characters.")
        self._url = f"{base_url.strip().rstrip('/')}/chat/completions"
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._retries = max_retries
        self._session = session or requests.Session()
        self._sleep = sleep
        self._temperature = temperature
        self._max_tokens = max_output_tokens

    def __repr__(self) -> str:
        return f"OpenAiCompatClient(url={self._url!r}, model={self._model!r})"

    def generate(self, *, system: str, messages: Sequence[Message],
                 tools: Sequence[dict[str, Any]]) -> LlmTurn:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": _to_messages(system, messages),
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }
        block = _tool_block(tools)
        if block:
            body["tools"] = block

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
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = self._session.post(self._url, headers=headers, json=body,
                                          timeout=self._timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise LlmError(
                "unavailable",
                f"Could not reach the model server ({type(exc).__name__}).") from None
        except requests.RequestException as exc:
            raise LlmError(
                "unavailable", f"Model request failed ({type(exc).__name__}).") from None

        status = response.status_code
        if status == 200:
            if len(response.content) > _MAX_BODY:
                raise LlmError("bad_response", "Model response too large.")
            try:
                data = response.json()
            except ValueError:
                raise LlmError("bad_response", "Model did not return JSON.") from None
            if not isinstance(data, dict):
                raise LlmError("bad_response", "Unexpected model response.")
            return data

        detail = _error_text(response)
        if status in (401, 403):
            raise LlmError("auth", "The model server rejected the credentials.")
        if status == 429:
            raise LlmError("rate_limited", "The model server is rate limiting requests.")
        if status >= 500:
            raise LlmError("unavailable", f"Model server error {status}.")
        raise LlmError("bad_request", f"Model rejected the request ({status}): {detail}")

    @staticmethod
    def _parse(data: dict[str, Any]) -> LlmTurn:
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise LlmError("bad_response", "No answer from the model (empty).")
        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        calls = []
        for i, raw in enumerate(message.get("tool_calls") or []):
            fn = raw.get("function") if isinstance(raw, dict) else None
            if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
                continue
            args: Any = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except ValueError:
                    args = {}
            call_id = raw.get("id")
            calls.append(ToolCall(name=fn["name"], args=args if isinstance(args, dict) else {},
                                  id=call_id if isinstance(call_id, str) and call_id
                                  else f"call_{i + 1}"))
        if not text and not calls:
            finish = choice.get("finish_reason") or "empty"
            kind = "blocked" if finish == "content_filter" else "bad_response"
            raise LlmError(kind, f"The model returned no content ({finish}).")
        return LlmTurn(text=text, tool_calls=tuple(calls))
