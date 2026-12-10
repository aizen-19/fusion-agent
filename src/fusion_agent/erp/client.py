"""A small, strict HTTP client for the Fusion ERP.

The token is a per-call argument and is never stored on the client, logged, or
placed in an exception, so one client can serve every user without any chance
of mixing their sessions up.
"""
from __future__ import annotations

import http.cookiejar
import json
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

import requests

from fusion_agent.config import Settings
from fusion_agent.erp.errors import (
    ErpAuthError,
    ErpBadResponse,
    ErpForbidden,
    ErpNotFound,
    ErpRejected,
    ErpUnavailable,
)

log = logging.getLogger("fusion_agent.erp")

_RETRYABLE_STATUS = frozenset({502, 503, 504})
_MAX_MESSAGE = 200


def _short(text: Any) -> str:
    """A bounded, single-line message from the ERP, safe to pass along."""
    s = " ".join(str(text).split())
    return s[:_MAX_MESSAGE]


def _server_message(payload: Any) -> str:
    if isinstance(payload, dict):
        for key in ("message", "detail", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return _short(value)
    return ""


class _NoCookies(http.cookiejar.CookiePolicy):
    """Accept no cookie and send none. One client serves every student, so a cookie the ERP
    set for one student's request must never ride along on the next student's."""
    netscape = True
    rfc2965 = hide_cookie2 = False

    def set_ok(self, cookie: http.cookiejar.Cookie, request: Any) -> bool:
        return False

    def return_ok(self, cookie: http.cookiejar.Cookie, request: Any) -> bool:
        return False

    def domain_return_ok(self, domain: str, request: Any) -> bool:
        return False

    def path_return_ok(self, path: str, request: Any) -> bool:
        return False


class ErpClient:
    def __init__(self, settings: Settings, session: requests.Session | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self._settings = settings
        self._session = session or requests.Session()
        self._session.cookies.set_policy(_NoCookies())
        self._sleep = sleep

    def reachable(self) -> bool:
        """True if the ERP answers at all (any status). No token, no student data."""
        try:
            response = self._session.get(self._settings.erp_base_url + "/", timeout=3,
                                         allow_redirects=False)
            response.close()
            return True
        except requests.RequestException:
            return False

    def get_json(self, path: str, token: str,
                 params: Mapping[str, str] | None = None) -> Any:
        """GET `path` as the holder of `token` and return the decoded JSON.

        `path` must be a plain absolute path chosen by our own code. A full URL
        is refused, so model-supplied text can never redirect the request to
        another host.
        """
        return self._send("GET", path, token, params=params, body=None, retry=True)

    def post_json(self, path: str, token: str, body: Mapping[str, Any], *,
                  read_only: bool) -> Any:
        """POST JSON to an endpoint that only *reads* (some ERP read endpoints take POST).

        `read_only` must be stated by the caller, which has checked the ERP source.
        Read-only POSTs are retried like GETs; anything else is sent exactly once,
        because repeating a write after a timeout could do it twice.
        """
        return self._send("POST", path, token, params=None, body=body, retry=read_only)

    def _send(self, method: str, path: str, token: str, *,
              params: Mapping[str, str] | None, body: Mapping[str, Any] | None,
              retry: bool) -> Any:
        if not token or not isinstance(token, str):
            raise ErpAuthError("No session token.", status=401)
        if (not path.startswith("/") or path.startswith("//")
                or "://" in path or "\\" in path or any(c in path for c in "\r\n")):
            raise ValueError("path must be a plain absolute path")

        url = self._settings.erp_base_url + path
        headers = {
            "Authorization": f"Token {token}",
            "Accept": "application/json",
            "User-Agent": "fusion-agent/0.1",
        }

        attempts = self._settings.erp_max_retries + 1 if retry else 1
        last: ErpUnavailable | None = None
        for attempt in range(attempts):
            if attempt:
                self._sleep(min(0.2 * (2 ** (attempt - 1)), 2.0))
            try:
                return self._once(method, url, headers, params, body)
            except ErpUnavailable as exc:
                last = exc
                log.warning("erp.unavailable method=%s path=%s attempt=%d status=%s",
                            method, path, attempt + 1, exc.status)
        assert last is not None
        raise last

    def _once(self, method: str, url: str, headers: Mapping[str, str],
              params: Mapping[str, str] | None, body: Mapping[str, Any] | None) -> Any:
        try:
            response = self._session.request(
                method, url, headers=headers, params=params, json=body,
                timeout=self._settings.erp_timeout_seconds,
                allow_redirects=False, stream=True)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise ErpUnavailable(f"{type(exc).__name__} reaching the ERP") from None
        except requests.RequestException as exc:
            raise ErpBadResponse(f"{type(exc).__name__} calling the ERP") from None

        try:
            status = response.status_code
            if 300 <= status < 400:
                # The ERP redirects to its HTML login page for a dead session.
                raise ErpAuthError("The ERP asked for a new sign-in.", status=401)

            raw = self._read_body(response)
            payload = self._decode(raw)

            if status == 401:
                raise ErpAuthError(_server_message(payload) or "Not authenticated.", 401)
            if status == 403:
                raise ErpForbidden(_server_message(payload) or "Forbidden.", 403)
            if status == 404:
                raise ErpNotFound(_server_message(payload) or "Not found.", 404)
            if status in _RETRYABLE_STATUS or status >= 500:
                raise ErpUnavailable(f"ERP returned {status}", status=status)
            if status in (400, 409, 422):
                raise ErpRejected(_server_message(payload) or "The ERP refused the request.",
                                  status)
            if status not in (200, 201):  # 201: the ERP answers "created" for new requests
                raise ErpBadResponse(f"Unexpected ERP status {status}", status=status)
            if payload is None:
                raise ErpBadResponse("The ERP returned an empty body.", status=status)
            return payload
        finally:
            response.close()

    def _read_body(self, response: requests.Response) -> bytes:
        limit = self._settings.erp_max_response_bytes
        declared = response.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise ErpBadResponse("ERP response is too large.")
        data = bytearray()
        for chunk in response.iter_content(chunk_size=8192):
            data.extend(chunk)
            if len(data) > limit:
                raise ErpBadResponse("ERP response is too large.")
        return bytes(data)

    @staticmethod
    def _decode(body: bytes) -> Any:
        if not body.strip():
            return None
        try:
            return json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ErpBadResponse("The ERP did not return JSON.") from None
