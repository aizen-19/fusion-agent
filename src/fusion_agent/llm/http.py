"""One careful way to call a model server over HTTP.

Redirects are not followed (a redirect that keeps the request body could send the whole
conversation somewhere else), the body is read in pieces and stopped once it passes the
limit, and the connection is always closed.
"""
from __future__ import annotations

from typing import Any

import requests

from fusion_agent.llm.base import LlmError

MAX_BODY = 2_000_000


def post_json(session: requests.Session, url: str, headers: dict[str, str],
              body: dict[str, Any], timeout: float, *, what: str,
              limit: int = MAX_BODY) -> tuple[int, bytes]:
    """POST `body` as JSON. Returns (status, bytes) with at most `limit` bytes read."""
    try:
        response = session.post(url, headers=headers, json=body, timeout=timeout,
                                allow_redirects=False, stream=True)
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise LlmError("unavailable",
                       f"Could not reach the {what} ({type(exc).__name__}).") from None
    except requests.RequestException as exc:
        raise LlmError("unavailable",
                       f"The {what} request failed ({type(exc).__name__}).") from None
    try:
        status = response.status_code
        if 300 <= status < 400:
            raise LlmError("bad_response", f"The {what} tried to redirect the request.")
        declared = response.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > limit:
            raise LlmError("bad_response", f"The {what} response was too large.")
        data = bytearray()
        try:
            for chunk in response.iter_content(chunk_size=16384):
                data.extend(chunk)
                if len(data) > limit:
                    raise LlmError("bad_response", f"The {what} response was too large.")
        except requests.RequestException as exc:
            raise LlmError("unavailable",
                           f"The {what} dropped the connection ({type(exc).__name__}).") from None
        return status, bytes(data)
    finally:
        response.close()


def error_text(raw: bytes) -> str:
    """The provider's own error text. Used only to classify a failure, never shown or logged:
    a provider can quote the rejected prompt, which may hold student data."""
    import json
    try:
        err = json.loads(raw).get("error", {})
        text = err.get("message", "") if isinstance(err, dict) else str(err)
        return " ".join(str(text).split())[:200]
    except (ValueError, AttributeError):
        return ""
