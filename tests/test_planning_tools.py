from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from fusion_agent.tools.planning import (
    GET_GRADUATION_OUTLOOK,
    GET_UPCOMING_DEADLINES,
    PLAN_CGPA_TARGET,
    _split,
    required_average_spi,
)

TODAY = date(2026, 11, 21)


def ctx_today(ctx_for, token="token-alice"):
    return replace(ctx_for(token), today=lambda: TODAY)


# ---- the arithmetic -----------------------------------------------------------------

def test_formula_is_the_credit_weighted_average() -> None:
    # CGPA 8.0 over 60 credits; 40 more credits at SPI x gives CGPA 9.0 when x = 10.5.
    assert required_average_spi(8.0, 60, 9.0, 40) == pytest.approx(10.5)
    assert required_average_spi(8.0, 60, 8.0, 40) == pytest.approx(8.0)


def test_target_uses_fusion_figures_and_default_credits(ctx_for) -> None:
    data = PLAN_CGPA_TARGET.run(ctx_for("token-alice"), {"target_cgpa": 8.5}).data
    assert data is not None
    # Alice: CGPA 8.27 over 57 graded credits; 148 - 57 = 91 credits ahead.
    assert data["credits_ahead"] == 91 and data["credits_graded_so_far"] == 57
    assert data["needed_average_spi"] == pytest.approx(8.64, abs=0.01)
    assert data["highest_cgpa_possible"] == pytest.approx(9.33, abs=0.01)
    assert data["lowest_cgpa_possible"] == pytest.approx(3.19, abs=0.01)
    assert data["verdict"] == "reachable" and "estimate" in data["assumption"]


def test_verdicts(ctx_for) -> None:
    run = lambda t, **kw: PLAN_CGPA_TARGET.run(ctx_for("token-alice"), {"target_cgpa": t, **kw}).data
    assert run(10)["verdict"] == "not_reachable"
    assert run(3)["verdict"] == "already_secured"
    assert run(8.5, credits_ahead=24)["needed_average_spi"] == pytest.approx(9.05, abs=0.01)


@pytest.mark.parametrize("args", [
    {}, {"target_cgpa": 0}, {"target_cgpa": 10.01}, {"target_cgpa": -1}, {"target_cgpa": "8"},
    {"target_cgpa": True}, {"target_cgpa": 8, "credits_ahead": 0},
    {"target_cgpa": 8, "credits_ahead": 151}, {"target_cgpa": 8, "credits_ahead": 2.5},
    {"target_cgpa": 8, "credits_ahead": True}, {"target_cgpa": 8, "student_id": "x"},
])
def test_target_rejects_bad_arguments(ctx_for, args) -> None:
    assert PLAN_CGPA_TARGET.run(ctx_for("token-alice"), args).error == "invalid_arguments"


def test_target_boundaries_are_accepted(ctx_for) -> None:
    assert PLAN_CGPA_TARGET.run(ctx_for("token-alice"), {"target_cgpa": 10}).ok
    assert PLAN_CGPA_TARGET.run(ctx_for("token-alice"),
                                {"target_cgpa": 0.1, "credits_ahead": 150}).ok


def test_no_published_result_means_no_plan(ctx_for) -> None:
    result = PLAN_CGPA_TARGET.run(ctx_for("token-bob"), {"target_cgpa": 8})
    assert not result.ok and result.error == "no_published_results"


# ---- outlook -------------------------------------------------------------------------

def test_outlook_combines_lookups_and_does_the_arithmetic(ctx_for) -> None:
    data = GET_GRADUATION_OUTLOOK.run(ctx_today(ctx_for), {}).data
    assert data is not None
    assert data["degree_credits"]["remaining"] == 68
    assert data["current_semester_registered_credits"] == 11
    assert data["semesters_after_current"] == 3                    # 8 - 5
    assert data["credits_still_needed_after_current_semester"] == 57  # 68 - 11
    assert data["average_credits_per_remaining_semester"] == 19    # ceil(57 / 3)
    assert data["pre_registration_done"] is True and data["cgpa"] == 8.27
    assert len(data["next_calendar_entries"]) == 3 and "assumption" in data


def test_outlook_survives_a_missing_optional_part(ctx_for) -> None:
    # Bob: no CPI, not pre-registered, fewer figures, but the rest still answers.
    data = GET_GRADUATION_OUTLOOK.run(ctx_today(ctx_for, "token-bob"), {}).data
    assert data is not None and "cgpa" not in data and data["pre_registration_done"] is False


def test_outlook_errors_are_plain(ctx_for) -> None:
    assert GET_GRADUATION_OUTLOOK.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert GET_GRADUATION_OUTLOOK.run(ctx_for("token-nobody"), {}).error == "session_expired"
    assert GET_GRADUATION_OUTLOOK.run(ctx_for("token-alice"), {"x": 1}).error == "invalid_arguments"


def test_normal_student_has_no_warning(ctx_for) -> None:
    data = GET_GRADUATION_OUTLOOK.run(ctx_today(ctx_for), {}).data
    assert data is not None and "warnings" not in data


def test_split_past_semester_eight_gives_no_confident_maths() -> None:
    out = _split(9, 20.0, 10.0)
    assert "semesters_after_current" not in out and "average_credits_per_remaining_semester" not in out
    assert "past the standard 8" in out["warnings"][0]


def test_split_in_semester_eight_with_credits_left_warns() -> None:
    out = _split(8, 30.0, 20.0)
    assert out["semesters_after_current"] == 0 and "average_credits_per_remaining_semester" not in out
    assert "last on the standard plan" in out["warnings"][0]


def test_split_in_semester_eight_with_nothing_left_is_clean() -> None:
    assert "warnings" not in _split(8, 20.0, 20.0)


def test_split_warns_when_the_load_looks_too_high() -> None:
    out = _split(2, 200.0, 20.0)                      # 180 over 6 semesters = 30: not yet
    assert "warnings" not in out
    assert "warnings" in _split(2, 202.0, 20.0)       # 182 / 6 -> 31


# ---- deadlines -----------------------------------------------------------------------

def test_deadlines_mark_ongoing_and_upcoming_with_day_counts(ctx_for) -> None:
    data = GET_UPCOMING_DEADLINES.run(ctx_today(ctx_for), {"days": 14}).data
    assert data is not None
    names = [(e["description"][:13], e["status"]) for e in data["events"]]
    assert names == [("Last date to ", "ongoing"), ("Course regist", "upcoming"),
                     ("End-semester ", "upcoming")]
    assert data["events"][0]["days_left"] == 3
    assert data["events"][1]["starts_in_days"] == 4 and data["events"][2]["starts_in_days"] == 10


def test_deadline_window_edges(ctx_for) -> None:
    ctx = ctx_today(ctx_for)
    assert len(GET_UPCOMING_DEADLINES.run(ctx, {"days": 4}).data["events"]) == 2   # start day 4 included
    assert len(GET_UPCOMING_DEADLINES.run(ctx, {"days": 3}).data["events"]) == 1   # day 4 excluded
    default = GET_UPCOMING_DEADLINES.run(ctx, {}).data
    assert default is not None and default["window_days"] == 14


def test_nothing_in_the_window_is_an_answer(ctx_for) -> None:
    ctx = replace(ctx_for("token-alice"), today=lambda: date(2030, 1, 1))
    data = GET_UPCOMING_DEADLINES.run(ctx, {"days": 7}).data
    assert data is not None and data["events"] == [] and "nothing" in data["note"]


@pytest.mark.parametrize("days", [0, 61, -3, "7", 2.5, True, None])
def test_deadline_days_must_be_a_sane_whole_number(ctx_for, days) -> None:
    assert GET_UPCOMING_DEADLINES.run(ctx_for("token-alice"), {"days": days}).error == \
        "invalid_arguments"


def test_deadline_outage_and_role(ctx_for) -> None:
    assert GET_UPCOMING_DEADLINES.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert GET_UPCOMING_DEADLINES.run(ctx_for("token-staff"), {}).error == "not_permitted"


# ---- review finding 13: a refused optional lookup must not end the whole answer -----------

def test_outlook_for_a_pg_student_answers_despite_blocked_lookups(ctx_for) -> None:
    # The ERP blocks pre-registration for PG/PhD (403). That part is optional.
    result = GET_GRADUATION_OUTLOOK.run(ctx_today(ctx_for, "token-pg"), {})
    assert result.ok and result.data is not None
    assert result.data["programme_category"] == "PG"
    assert "pre_registration_done" not in result.data       # skipped, not invented
    assert "semester-by-semester split" in result.data["note"]


@pytest.mark.parametrize("failure", ["ErpForbidden", "ErpRejected", "ErpNotFound",
                                     "ErpUnavailable", "ErpBadResponse"])
def test_every_kind_of_optional_failure_is_skipped(ctx_for, failure) -> None:
    from fusion_agent import erp
    from fusion_agent.tools.base import Tool, ToolResult
    from fusion_agent.tools.planning import _soft

    exc = getattr(erp, failure)
    broken = Tool(name="x", description="x", input_schema={"type": "object", "properties": {}},
                  handler=lambda c, a: (_ for _ in ()).throw(
                      exc("nope") if failure == "ErpRejected" else exc()))
    assert _soft(ctx_for("token-alice"), broken) is None
    ok = Tool(name="y", description="y", input_schema={"type": "object", "properties": {}},
              handler=lambda c, a: ToolResult.success({"a": 1}))
    assert _soft(ctx_for("token-alice"), ok) == {"a": 1}
