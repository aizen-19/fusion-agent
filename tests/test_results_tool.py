from __future__ import annotations

import pytest

from fusion_agent.erp import ErpClient, ErpUnavailable
from fusion_agent.tools import default_registry
from fusion_agent.tools.results import GET_CGPA


def test_cgpa_falls_back_to_the_latest_published_semester(ctx_for) -> None:
    result = GET_CGPA.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None
    assert result.data["cgpa"] == 8.27
    assert result.data["as_of_semester"] == {
        "number": 3, "type": "Odd Semester", "spi": 8.0,
        "credits_this_semester": 23.0, "total_credits": 57.0}  # sem 4 is not announced


def test_nothing_published_is_a_plain_answer_not_a_crash(ctx_for) -> None:
    for token in ("token-bob", "token-staff"):
        result = GET_CGPA.run(ctx_for(token), {})
        assert not result.ok and result.error == "no_published_results"
        assert "no published results" in result.message.lower()


def test_tool_takes_no_arguments_so_it_cannot_be_aimed_elsewhere(ctx_for) -> None:
    for args in ({"student_id": "20XB002"}, {"semester_no": 1}):
        result = GET_CGPA.run(ctx_for("token-alice"), args)
        assert result.error == "invalid_arguments"


def test_erp_faults_become_plain_results(ctx_for) -> None:
    assert GET_CGPA.run(ctx_for("token-down"), {}).error == "erp_unavailable"
    assert GET_CGPA.run(ctx_for("not-a-token"), {}).error == "session_expired"


def test_it_is_registered_and_read_only() -> None:
    assert "get_my_cgpa" in default_registry().names()
    assert GET_CGPA.read_only


def test_read_only_post_is_retried_but_a_write_style_post_is_sent_once(
        erp: ErpClient, sleeps: list[float]) -> None:
    body = {"semester_no": 1, "semester_type": "Odd Semester"}
    with pytest.raises(ErpUnavailable):
        erp.post_json("/examination/api/check_result/", "token-down", body, read_only=True)
    assert sleeps  # waited between retries
    sleeps.clear()
    with pytest.raises(ErpUnavailable):
        erp.post_json("/examination/api/check_result/", "token-down", body, read_only=False)
    assert not sleeps  # exactly one attempt: repeating a write could do it twice


def test_post_refuses_full_urls(erp: ErpClient) -> None:
    with pytest.raises(ValueError):
        erp.post_json("https://evil.example/x", "token-alice", {}, read_only=True)


def test_spi_history_lists_every_published_semester_in_order(ctx_for) -> None:
    from fusion_agent.tools.results import GET_SPI_HISTORY
    result = GET_SPI_HISTORY.run(ctx_for("token-alice"), {})
    assert result.ok and result.data is not None
    assert [(r["semester"], r["spi"]) for r in result.data["semesters"]] == [
        (1, 8.2), (2, 8.6), (3, 8.0)]          # semester 4 is not announced: left out
    assert result.data["latest_cgpa"] == 8.27


def test_spi_history_with_nothing_published_is_a_plain_answer(ctx_for) -> None:
    from fusion_agent.tools.results import GET_SPI_HISTORY
    for token in ("token-bob", "token-staff"):
        assert GET_SPI_HISTORY.run(ctx_for(token), {}).error == "no_published_results"
    assert GET_SPI_HISTORY.run(ctx_for("token-alice"), {"semester_no": 1}).error == "invalid_arguments"
    assert GET_SPI_HISTORY.run(ctx_for("token-down"), {}).error == "erp_unavailable"
