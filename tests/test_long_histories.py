"""CGPA and SPI history for students whose newest results are not published, or who have
many semesters. Uses a fake ERP so the shape of the history is fully controlled."""
from __future__ import annotations

from typing import Any

from fusion_agent.tools.base import ToolContext
from fusion_agent.tools.results import (
    GET_CGPA,
    GET_SPI_HISTORY,
    MAX_HISTORY_SEMESTERS,
    MAX_SEMESTERS_TRIED,
)


class FakeErp:
    def __init__(self, published: dict[int, float], total: int) -> None:
        self.published = published
        self.total = total
        self.reads = 0

    def get_json(self, path: str, token: str, params: Any = None) -> Any:
        return {"semesters": [{"semester_no": n, "semester_type": "Odd"}
                              for n in range(1, self.total + 1)]}

    def post_json(self, path: str, token: str, body: Any, *, read_only: bool) -> Any:
        self.reads += 1
        n = body["semester_no"]
        if n not in self.published:
            return {"success": False}
        return {"success": True, "cpi": self.published[n], "spi": 8.0, "su": 20, "tu": 20 * n}


def ctx(erp: FakeErp) -> ToolContext:
    return ToolContext(erp=erp, token="t")  # type: ignore[arg-type]


def test_cgpa_finds_an_older_published_result_behind_several_unpublished_ones() -> None:
    erp = FakeErp({4: 7.9}, total=8)             # semesters 5 to 8 not published
    data = GET_CGPA.run(ctx(erp), {}).data
    assert data is not None and data["cgpa"] == 7.9 and data["as_of_semester"]["number"] == 4


def test_cgpa_says_when_it_did_not_look_everywhere() -> None:
    total = MAX_SEMESTERS_TRIED + 3
    result = GET_CGPA.run(ctx(FakeErp({1: 6.5}, total=total)), {})
    assert result.error == "results_search_incomplete"
    assert "cannot tell your CGPA" in (result.message or "")


def test_cgpa_with_nothing_published_is_a_plain_none() -> None:
    assert GET_CGPA.run(ctx(FakeErp({}, total=4)), {}).error == "no_published_results"


def test_history_keeps_the_newest_semesters_and_says_what_was_left_out() -> None:
    total = MAX_HISTORY_SEMESTERS + 1
    published = {n: 6.0 + n / 10 for n in range(1, total + 1)}
    data = GET_SPI_HISTORY.run(ctx(FakeErp(published, total=total)), {}).data
    assert data is not None
    shown = [row["semester"] for row in data["semesters"]]
    assert shown == list(range(2, total + 1))                   # oldest dropped, not newest
    assert data["latest_cgpa"] == published[total]
    assert "oldest semester(s) are not shown" in data["note"]
