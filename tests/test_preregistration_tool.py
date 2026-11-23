from __future__ import annotations

from fusion_agent.tools.preregistration import GET_PREREGISTRATION


def test_ranked_choices_are_grouped_by_slot_best_first_and_unranked_are_left_out(ctx_for) -> None:
    data = GET_PREREGISTRATION.run(ctx_for("token-alice"), {}).data
    assert data is not None and data["pre_registered"] is True
    assert data["next_semester_number"] == 6
    elective, core = data["slots"]
    assert elective["slot"] == "Professional Elective 2"
    assert [(c["priority"], c["code"]) for c in elective["ranked_choices"]] == [
        (1, "CS401"), (2, "CS402")]
    assert [c["code"] for c in core["ranked_choices"]] == ["CS403"]
    assert "Robotics" not in str(data)  # offered but not ranked


def test_the_result_does_not_sum_credits_or_call_them_final_courses(ctx_for) -> None:
    data = GET_PREREGISTRATION.run(ctx_for("token-alice"), {}).data
    assert data is not None and "total_credits" not in data and "courses" not in data
    assert "preferences" in data["note"] and "final allocation" in data["note"]


def test_not_yet_pre_registered_is_an_answer_and_options_are_not_dumped(ctx_for) -> None:
    data = GET_PREREGISTRATION.run(ctx_for("token-bob"), {}).data
    assert data is not None and data["pre_registered"] is False
    assert "Control" not in str(data)


def test_permissions_arguments_and_outage(ctx_for) -> None:
    for token in ("token-staff", "token-pg"):
        assert GET_PREREGISTRATION.run(ctx_for(token), {}).error == "not_permitted"
    assert GET_PREREGISTRATION.run(ctx_for("token-alice"), {"semester": 6}).error == \
        "invalid_arguments"
    assert GET_PREREGISTRATION.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert GET_PREREGISTRATION.run(ctx_for("token-html"), {}).error == "bad_response"
