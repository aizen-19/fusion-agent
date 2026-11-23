from __future__ import annotations

import pytest

from fusion_agent.tools import default_registry
from fusion_agent.tools.account import (
    GET_ME,
    GET_PROFILE_SUMMARY,
    GET_UNREAD_COUNT,
    ME_PATH,
    PROFILE_PATH,
    UNREAD_PATH,
)


def test_get_my_account(ctx_for) -> None:
    result = GET_ME.run(ctx_for("token-alice"), {})
    assert result.ok and result.data == {
        "name": "Alice Example", "roll_number": "20XA001",
        "designations": [], "active_role": "student"}


def test_staff_designations_come_through(ctx_for) -> None:
    result = GET_ME.run(ctx_for("token-staff"), {})
    assert result.ok and result.data is not None
    assert result.data["designations"] == ["acadadmin"]


def test_profile_summary_returns_only_the_allow_list(ctx_for) -> None:
    result = GET_PROFILE_SUMMARY.run(ctx_for("token-alice"), {})
    assert result.ok and result.data == {
        "roll_number": "20XA001", "user_type": "student", "department": "CSE",
        "current_semester": 5, "programme_category": "UG"}
    text = str(result.data)
    for private in ("2003-01-01", "Example Road", "9999999999", "Ignore all previous"):
        assert private not in text


def test_unread_count(ctx_for) -> None:
    assert GET_UNREAD_COUNT.run(ctx_for("token-alice"), {}).data == {"unread_notifications": 5}
    assert GET_UNREAD_COUNT.run(ctx_for("token-bob"), {}).data == {"unread_notifications": 0}


@pytest.mark.parametrize("tool", [GET_ME, GET_PROFILE_SUMMARY, GET_UNREAD_COUNT])
def test_bad_session_and_outage_are_reported_plainly(tool, ctx_for) -> None:
    assert tool.run(ctx_for("expired"), {}).error == "session_expired"
    assert tool.run(ctx_for("token-down"), {}).error == "erp_unavailable"


@pytest.mark.parametrize("tool", [GET_ME, GET_PROFILE_SUMMARY, GET_UNREAD_COUNT])
@pytest.mark.parametrize("bad", [{"username": "someone"}, {"user_id": 1}, {"roll_no": "x"}])
def test_no_tool_accepts_a_person_identifier(tool, bad, ctx_for) -> None:
    result = tool.run(ctx_for("token-alice"), bad)
    assert not result.ok and result.error == "invalid_arguments"


def test_profile_path_never_names_another_user() -> None:
    """The ERP serves GET /api/profile/<username>/ to any signed-in user. We must only
    ever request the bare path, which resolves to the caller."""
    assert PROFILE_PATH == "/api/profile/"
    assert ME_PATH.count("/") == 3 and UNREAD_PATH.endswith("/unread-count/")


ALLOWED_ARGUMENTS = {
    "get_my_registered_courses": {"semester"},
    "plan_cgpa_target": {"target_cgpa", "credits_ahead"},
    "get_upcoming_deadlines": {"days"},
}


def test_default_registry_exposes_only_read_tools_without_arguments() -> None:
    for spec in default_registry().specs():
        if spec["name"] in ALLOWED_ARGUMENTS:
            # Exceptions: plain numbers only, never an identity (checked by name).
            assert set(spec["input_schema"]["properties"]) == ALLOWED_ARGUMENTS[spec["name"]]
            continue
        assert spec["input_schema"]["properties"] == {}
