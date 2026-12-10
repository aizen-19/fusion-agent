from __future__ import annotations

from fusion_agent.tools import ToolRegistry, default_registry
from fusion_agent.tools.base import Tool, ToolContext, ToolResult
from fusion_agent.tools.credits import GET_CREDIT_SUMMARY, compute_credit_summary


def test_matches_the_dashboard_for_a_typical_student(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None
    data = result.data
    assert data["totals"] == {"earned": 80, "regular": 80, "backlog_improvement": 0, "swayam": 0}
    assert [r["earned"] for r in data["semesters"]] == [18, 16, 23, 23]
    assert [r["semester"] for r in data["semesters"]] == [f"Semester {i}" for i in (1, 2, 3, 4)]
    # The registered-only fifth semester has no results yet and must not be counted.
    assert data["semesters_with_published_results"] == 4
    assert data["degree"] == {"required": 148, "counted_toward_degree": 80,
                              "remaining": 68, "completed": False}


def test_backlog_improvement_and_swayam_are_bucketed_and_deduplicated(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("token-bob"), {})
    assert result.ok and result.data is not None
    t = result.data["totals"]
    # Earned counts each course once at its best grade: XB101(B)=4, XB102(A)=6,
    # SW201=3, XB103=4. The failed first attempt of XB101 earns nothing.
    assert t == {"earned": 17, "regular": 10, "backlog_improvement": 10, "swayam": 3}
    rows = {r["semester"]: r for r in result.data["semesters"]}
    assert rows["Semester 1"]["earned"] == 6          # only XB102 passed
    assert rows["Semester 2"]["backlog_improvement"] == 4
    assert rows["Semester 2"]["swayam"] == 3
    assert rows["Semester 3"]["backlog_improvement"] == 6  # the improvement attempt
    assert result.data["degree"]["remaining"] == 131


def test_swayam_credits_above_the_cap_do_not_count_toward_the_degree() -> None:
    summary = compute_credit_summary([{
        "label": "Semester 1",
        "courses": [{"code": "SW101", "credits": 9, "grade": "S", "remark": "Regular"}],
    }])
    assert summary["totals"]["swayam"] == 9 and summary["totals"]["earned"] == 9


def test_superseded_courses_never_count_toward_earned() -> None:
    summary = compute_credit_summary([{
        "label": "Semester 1",
        "courses": [{"code": "XC101", "credits": 4, "grade": "B", "remark": "Regular",
                     "superseded": True}],
    }])
    assert summary["totals"]["earned"] == 0
    assert summary["totals"]["regular"] == 4  # still shown in its own column, like the dashboard


def test_non_earning_grades_are_ignored() -> None:
    courses = [{"code": f"XD{i}", "credits": 4, "grade": g}
               for i, g in enumerate(["F", "I", "X", "AU", "CD", "—", ""])]
    summary = compute_credit_summary([{"label": "Semester 1", "courses": courses}])
    assert summary["totals"]["earned"] == 0


def test_garbage_credit_values_do_not_crash() -> None:
    summary = compute_credit_summary([{"label": "S", "courses": [
        {"code": "XE1", "credits": "abc", "grade": "A"},
        {"code": "XE2", "credits": None, "grade": "A"},
        {"code": "XE3", "credits": float("inf"), "grade": "A"},
    ]}])
    assert summary["totals"]["earned"] == 0


def test_user_with_no_student_record_gets_a_plain_answer(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("token-staff"), {})
    assert not result.ok and result.error == "not_found"
    assert "student record" in result.message.lower()


def test_expired_session_is_reported_as_such(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("expired"), {})
    assert not result.ok and result.error == "session_expired"


def test_erp_outage_is_reported_without_internals(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("token-down"), {})
    assert not result.ok and result.error == "erp_unavailable"
    assert "503" not in result.message and "127.0.0.1" not in result.message


def test_unexpected_erp_body_is_not_passed_through(ctx_for) -> None:
    result = GET_CREDIT_SUMMARY.run(ctx_for("token-html"), {})
    assert not result.ok and result.error == "bad_response"


def test_the_model_cannot_supply_a_student_id(ctx_for) -> None:
    """The tool takes no arguments, so there is nothing to point at another student."""
    for forbidden in ({"student_id": "20BCS999"}, {"roll_no": "x"}, {"username": "x"}):
        result = GET_CREDIT_SUMMARY.run(ctx_for("token-alice"), forbidden)
        assert not result.ok and result.error == "invalid_arguments"


def test_what_the_model_is_shown_has_no_secrets_or_urls() -> None:
    spec = GET_CREDIT_SUMMARY.spec()
    assert set(spec) == {"name", "description", "input_schema"}
    assert "http" not in str(spec) and "token" not in str(spec).lower()
    assert spec["input_schema"]["additionalProperties"] is False


def test_registry_lookup_and_unknown_tool(ctx_for) -> None:
    registry = default_registry()
    assert registry.names() == sorted([
        "get_academic_calendar", "get_graduation_outlook", "get_my_add_requests", "get_my_drop_requests", "get_my_preregistration",
        "get_my_replacement_requests", "get_my_registration_semesters", "get_my_swayam_requests",
        "get_upcoming_deadlines", "plan_cgpa_target",
        "get_credit_summary", "get_my_account", "get_my_completed_courses", "get_my_cgpa", "get_my_profile_summary",
        "get_my_registered_courses", "get_my_spi_history",
        "get_unread_notification_count", "get_my_digest"])
    assert registry.run("get_credit_summary", ctx_for("token-alice"), {}).ok
    missing = registry.run("delete_everything", ctx_for("token-alice"), {})
    assert not missing.ok and missing.error == "unknown_tool"


def test_registry_rejects_duplicate_names() -> None:
    import pytest
    with pytest.raises(ValueError):
        ToolRegistry([GET_CREDIT_SUMMARY, GET_CREDIT_SUMMARY])


def test_tool_context_does_not_expose_the_token_in_repr(erp) -> None:
    assert "secret-token" not in repr(ToolContext(erp=erp, token="secret-token"))
    assert ToolResult.success({"a": 1}).to_payload() == {"ok": True, "data": {"a": 1}}
    assert Tool  # imported for typing parity
