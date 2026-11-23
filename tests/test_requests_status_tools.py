from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from fusion_agent.tools.requests_status import (
    GET_ACADEMIC_CALENDAR,
    GET_ADD_REQUESTS,
    GET_DROP_REQUESTS,
    GET_REPLACEMENT_REQUESTS,
)

REQUEST_TOOLS = [GET_DROP_REQUESTS, GET_ADD_REQUESTS, GET_REPLACEMENT_REQUESTS]
ALL_TOOLS = [GET_ACADEMIC_CALENDAR, *REQUEST_TOOLS]


def _with_today(ctx, day: date):
    return replace(ctx, today=lambda: day)


def test_drop_requests_show_status_and_only_allow_listed_fields(ctx_for) -> None:
    data = GET_DROP_REQUESTS.run(ctx_for("token-alice"), {}).data
    assert data is not None and data["count"] == 2
    first = data["requests"][0]
    assert first["course"] == {"code": "CS302", "name": "Databases"}
    assert first["status"] == "PENDING" and first["processed_at"] is None
    assert data["requests"][1]["status"] == "APPROVED"
    assert "'id'" not in str(data)  # internal ids are not passed on


def test_add_and_replacement_requests(ctx_for) -> None:
    add = GET_ADD_REQUESTS.run(ctx_for("token-alice"), {}).data
    assert add is not None and add["requests"][0]["status"] == "REJECTED"
    rep = GET_REPLACEMENT_REQUESTS.run(ctx_for("token-bob"), {}).data
    assert rep is not None
    assert rep["requests"][0]["old_course"]["code"] == "EC201"
    assert rep["requests"][0]["new_course"]["name"] == "Signals Lab"


@pytest.mark.parametrize("tool", REQUEST_TOOLS)
def test_no_requests_is_an_answer_not_an_error(tool, ctx_for) -> None:
    # Bob has no drop or add requests; Alice has no replacement requests.
    token = "token-alice" if tool is GET_REPLACEMENT_REQUESTS else "token-bob"
    result = tool.run(ctx_for(token), {})
    assert result.ok and result.data is not None
    assert result.data["requests"] == [] and "no " in result.data["note"]


@pytest.mark.parametrize("tool", REQUEST_TOOLS)
def test_pg_phd_and_staff_get_a_plain_not_permitted(tool, ctx_for) -> None:
    for token in ("token-pg", "token-staff"):
        result = tool.run(ctx_for(token), {})
        assert not result.ok and result.error == "not_permitted"


def test_calendar_is_sorted_filtered_and_cleaned(ctx_for) -> None:
    ctx = _with_today(ctx_for("token-alice"), date(2026, 11, 21))
    data = GET_ACADEMIC_CALENDAR.run(ctx, {}).data
    assert data is not None and data["today"] == "2026-11-21"
    descriptions = [e["description"] for e in data["events"]]
    assert descriptions[0] == "Last date to drop a course"  # earliest first
    assert not any(d.startswith("Old:") for d in descriptions)  # ended long ago
    assert chr(0x202E) not in str(data)  # bidi control characters are stripped
    assert [e["from_date"] for e in data["events"]] == sorted(e["from_date"] for e in data["events"])


def test_calendar_with_nothing_current_says_so(ctx_for) -> None:
    ctx = _with_today(ctx_for("token-alice"), date(2030, 1, 1))
    data = GET_ACADEMIC_CALENDAR.run(ctx, {}).data
    assert data is not None and data["events"] == [] and "no current" in data["note"]


@pytest.mark.parametrize("tool", ALL_TOOLS)
def test_tools_take_no_arguments(tool, ctx_for) -> None:
    assert tool.spec()["input_schema"]["additionalProperties"] is False
    for args in ({"student_id": "x"}, {"semester": 1}, {"username": "bob"}):
        assert tool.run(ctx_for("token-alice"), args).error == "invalid_arguments"


@pytest.mark.parametrize("tool", ALL_TOOLS)
def test_outage_and_expired_session(tool, ctx_for) -> None:
    assert tool.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert tool.run(ctx_for("token-nobody"), {}).error == "session_expired"
    assert tool.run(ctx_for("token-html"), {}).error == "bad_response"
