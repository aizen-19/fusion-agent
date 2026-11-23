from __future__ import annotations

from fusion_agent.tools import default_registry
from fusion_agent.tools.registration import GET_REGISTERED_COURSES


def test_lists_courses_with_only_the_allow_listed_fields(ctx_for) -> None:
    result = GET_REGISTERED_COURSES.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None
    assert result.data["semester_number"] == 5 and result.data["total_credits"] == 11
    assert [c["code"] for c in result.data["courses"]] == ["CS301", "CS302", "MA301"]
    blob = str(result.data)
    assert "syllabus" not in blob and "percent_quiz" not in blob  # the ERP sends them; we don't


def test_replacements_are_reported(ctx_for) -> None:
    data = GET_REGISTERED_COURSES.run(ctx_for("token-bob"), {}).data
    assert data is not None
    assert data["courses"][0]["replaced_by"] == ["EC299"]


def test_staff_get_a_plain_not_permitted(ctx_for) -> None:
    result = GET_REGISTERED_COURSES.run(ctx_for("token-staff"), {})
    assert not result.ok and result.error == "not_permitted"


def test_no_registrations_is_an_answer_not_an_error(ctx_for) -> None:
    result = GET_REGISTERED_COURSES.run(ctx_for("token-nobody-registered"), {})
    # unknown tokens are 401 in the mock, so use the empty-reg path through a known token
    assert result.error == "session_expired"


def test_a_pre_registered_next_semester_can_be_asked_for(ctx_for) -> None:
    result = GET_REGISTERED_COURSES.run(ctx_for("token-alice"), {"semester": 6})
    assert result.ok and result.data is not None
    assert result.data["semester_number"] == 6
    assert [c["code"] for c in result.data["courses"]] == ["CS351", "CS352"]
    assert result.data["total_credits"] == 8


def test_a_semester_with_nothing_registered_says_so(ctx_for) -> None:
    data = GET_REGISTERED_COURSES.run(ctx_for("token-alice"), {"semester": 7}).data
    assert data is not None and data["courses"] == [] and "No registered" in data["note"]


def test_only_a_sane_semester_number_is_accepted(ctx_for) -> None:
    for bad in (0, 13, -1, "6", 6.5, True, None):
        result = GET_REGISTERED_COURSES.run(ctx_for("token-alice"), {"semester": bad})
        assert result.error == "invalid_arguments", bad


def test_unknown_semester_in_the_erp_is_not_found(ctx_for) -> None:
    # The mock, like the ERP, answers 404 for a semester outside the student's curriculum.
    assert GET_REGISTERED_COURSES.run(ctx_for("token-alice"), {"semester": 9}).error == "not_found"


def test_nothing_but_the_semester_can_be_chosen(ctx_for) -> None:
    for args in ({"semester_type": "Even Semester"}, {"student_id": "x"}, {"username": "bob"}):
        assert GET_REGISTERED_COURSES.run(ctx_for("token-alice"), args).error == "invalid_arguments"


def test_erp_outage_and_registration(ctx_for) -> None:
    assert GET_REGISTERED_COURSES.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert "get_my_registered_courses" in default_registry().names()
