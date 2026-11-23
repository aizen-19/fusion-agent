from __future__ import annotations

import pytest

from fusion_agent.tools.extra_reads import GET_REGISTRATION_SEMESTERS, GET_SWAYAM_REQUESTS


def test_swayam_requests_with_allow_listed_fields(ctx_for) -> None:
    data = GET_SWAYAM_REQUESTS.run(ctx_for("token-alice"), {}).data
    assert data is not None and data["count"] == 1
    row = data["requests"][0]
    assert row["status"] == "PENDING" and row["new_course"]["code"] == "SW201"
    assert row["slot"] == "SW1" and row["old_course"]["name"] == "Philosophy"
    assert "'id'" not in str(data) and "semester_no" not in str(data)


def test_no_swayam_requests_is_an_answer(ctx_for) -> None:
    data = GET_SWAYAM_REQUESTS.run(ctx_for("token-bob"), {}).data
    assert data is not None and data["requests"] == [] and "no Swayam" in data["note"]


def test_registration_semesters(ctx_for) -> None:
    data = GET_REGISTRATION_SEMESTERS.run(ctx_for("token-alice"), {}).data
    assert data is not None
    assert [s["semester"] for s in data["semesters_with_registrations"]] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("tool", [GET_SWAYAM_REQUESTS, GET_REGISTRATION_SEMESTERS])
def test_roles_arguments_and_faults(tool, ctx_for) -> None:
    assert tool.run(ctx_for("token-staff"), {}).error == "not_permitted"
    assert tool.run(ctx_for("token-alice"), {"request_type": "x"}).error == "invalid_arguments"
    assert tool.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert tool.run(ctx_for("token-html"), {}).error == "bad_response"
    assert tool.run(ctx_for("token-nobody"), {}).error == "session_expired"


def test_pg_phd_blocked_from_swayam_only(ctx_for) -> None:
    assert GET_SWAYAM_REQUESTS.run(ctx_for("token-pg"), {}).error == "not_permitted"
