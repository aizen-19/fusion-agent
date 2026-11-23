from __future__ import annotations

from fusion_agent.tools.credits import GET_COMPLETED_COURSES


def test_lists_published_semesters_with_grades_and_skips_registered_only(ctx_for) -> None:
    result = GET_COMPLETED_COURSES.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None
    sems = result.data["semesters"]
    assert [s["semester"] for s in sems] == ["Semester 1", "Semester 2", "Semester 3",
                                             "Semester 4"]   # semester 5 is not graded yet
    assert sum(len(s["courses"]) for s in sems) == 16
    first = sems[0]["courses"][0]
    assert first == {"code": "XA101", "name": "Course XA101", "credits": 6, "grade": "A",
                     "earned_credits": True, "kind": "Regular",
                     "replaced_by_better_attempt": False}


def test_failed_and_backlog_courses_are_marked_so_the_model_can_tell(ctx_for) -> None:
    data = GET_COMPLETED_COURSES.run(ctx_for("token-bob"), {}).data
    assert data is not None
    first_attempt = data["semesters"][0]["courses"][0]
    assert first_attempt["grade"] == "F" and first_attempt["earned_credits"] is False
    retake = data["semesters"][1]["courses"][0]
    assert retake["kind"] == "Backlog" and retake["earned_credits"] is True


def test_only_allow_listed_fields_are_returned(ctx_for) -> None:
    data = GET_COMPLETED_COURSES.run(ctx_for("token-alice"), {}).data
    assert data is not None
    keys = {k for s in data["semesters"] for c in s["courses"] for k in c}
    assert keys == {"code", "name", "credits", "grade", "earned_credits", "kind",
                    "replaced_by_better_attempt"}


def test_no_arguments_and_plain_errors(ctx_for) -> None:
    assert GET_COMPLETED_COURSES.run(ctx_for("token-alice"), {"student_id": "x"}
                                     ).error == "invalid_arguments"
    assert GET_COMPLETED_COURSES.run(ctx_for("token-staff"), {}).error == "not_found"
    assert GET_COMPLETED_COURSES.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert GET_COMPLETED_COURSES.run(ctx_for("token-html"), {}).error == "bad_response"
