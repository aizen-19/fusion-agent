from __future__ import annotations

import logging

import pytest

from fusion_agent.config import Settings
from fusion_agent.erp import (
    ErpAuthError,
    ErpBadResponse,
    ErpClient,
    ErpNotFound,
    ErpUnavailable,
)

PATH = "/examination/api/student/credit_summary/"


def test_returns_json_for_a_valid_token(erp: ErpClient) -> None:
    payload = erp.get_json(PATH, "token-alice")
    assert payload["success"] is True and len(payload["semesters"]) == 5


def test_401_becomes_auth_error(erp: ErpClient) -> None:
    with pytest.raises(ErpAuthError):
        erp.get_json(PATH, "not-a-real-token")


def test_404_becomes_not_found_with_server_message(erp: ErpClient) -> None:
    with pytest.raises(ErpNotFound) as info:
        erp.get_json(PATH, "token-staff")
    assert info.value.message == "Student record not found."


def test_5xx_is_retried_then_reported_unavailable(erp: ErpClient, sleeps: list[float]) -> None:
    with pytest.raises(ErpUnavailable):
        erp.get_json(PATH, "token-down")
    assert len(sleeps) == 2  # 3 attempts, 2 back-offs


def test_html_instead_of_json_is_bad_response(erp: ErpClient) -> None:
    with pytest.raises(ErpBadResponse):
        erp.get_json(PATH, "token-html")


def test_redirect_to_login_is_treated_as_expired_session(erp: ErpClient) -> None:
    with pytest.raises(ErpAuthError):
        erp.get_json(PATH, "token-redirect")


def test_oversized_response_is_refused(settings: Settings) -> None:
    small = Settings(erp_base_url=settings.erp_base_url, erp_max_response_bytes=10_000,
                     allow_insecure_http=True, erp_max_retries=0)
    with pytest.raises(ErpBadResponse):
        ErpClient(small).get_json(PATH, "token-huge")


@pytest.mark.parametrize("path", [
    "https://evil.example/x", "//evil.example/x", "no-leading-slash",
    "/ok\r\nX-Injected: 1", "/back\\slash",
])
def test_refuses_anything_but_a_plain_absolute_path(erp: ErpClient, path: str) -> None:
    with pytest.raises(ValueError):
        erp.get_json(path, "token-alice")


@pytest.mark.parametrize("token", ["", None])
def test_missing_token_never_reaches_the_network(erp: ErpClient, token) -> None:
    with pytest.raises(ErpAuthError):
        erp.get_json(PATH, token)


def test_connection_failure_is_unavailable(sleeps: list[float]) -> None:
    dead = Settings(erp_base_url="http://127.0.0.1:1", erp_timeout_seconds=1,
                    erp_max_retries=1, allow_insecure_http=True)
    with pytest.raises(ErpUnavailable):
        ErpClient(dead, sleep=sleeps.append).get_json(PATH, "token-alice")


def test_token_is_never_logged_or_put_in_errors(erp: ErpClient, caplog) -> None:
    secret = "token-down"
    with caplog.at_level(logging.DEBUG), pytest.raises(ErpUnavailable) as info:
        erp.get_json(PATH, secret)
    assert secret not in caplog.text
    assert secret not in str(info.value) and secret not in repr(info.value)
