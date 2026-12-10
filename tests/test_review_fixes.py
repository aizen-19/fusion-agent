"""Security-review findings 15, 16 and 18: what students are told."""
from __future__ import annotations

import pytest

from fusion_agent.erp import ErpRejected
from fusion_agent.tools.base import Tool
from fusion_agent.tools.extra_reads import GET_SWAYAM_REQUESTS
from fusion_agent.tools.preregistration import GET_PREREGISTRATION
from fusion_agent.tools.registration import GET_REGISTERED_COURSES
from fusion_agent.tools.requests_status import (
    GET_ADD_REQUESTS,
    GET_DROP_REQUESTS,
    GET_REPLACEMENT_REQUESTS,
)
from fusion_agent.tools.results import GET_CGPA, GET_SPI_HISTORY

UG_ONLY = [GET_DROP_REQUESTS, GET_ADD_REQUESTS, GET_REPLACEMENT_REQUESTS,
           GET_SWAYAM_REQUESTS, GET_PREREGISTRATION]


@pytest.mark.parametrize("tool", UG_ONLY, ids=lambda t: t.name)
def test_pg_students_are_told_the_feature_is_for_ug(tool, ctx_for) -> None:
    result = tool.run(ctx_for("token-pg"), {})
    assert result.error == "not_permitted"
    assert "UG students" in result.message and "role" not in result.message


def test_other_forbidden_tools_keep_the_role_wording(ctx_for) -> None:
    result = GET_REGISTERED_COURSES.run(ctx_for("token-staff"), {})
    assert result.error == "not_permitted" and "role" in result.message


def _rejecting(read_only: bool) -> Tool:
    def handler(ctx, args):
        raise ErpRejected("No academic calendar event named 'Pre Registration 9 2026'")
    return Tool(name="x", description="x", input_schema={"type": "object", "properties": {}},
                handler=handler, read_only=read_only)


def test_read_tools_do_not_pass_fusions_own_wording_to_students(ctx_for) -> None:
    result = _rejecting(True).run(ctx_for("token-alice"), {})
    assert result.error == "rejected"
    assert "Pre Registration" not in result.message and "calendar event" not in result.message
    assert "enrolment status" in result.message


def test_actions_still_show_fusions_reason(ctx_for) -> None:
    result = _rejecting(False).run(ctx_for("token-alice"), {})
    assert result.error == "rejected" and "Pre Registration 9 2026" in result.message


@pytest.mark.parametrize("tool", [GET_CGPA, GET_SPI_HISTORY], ids=lambda t: t.name)
def test_unpublished_results_are_explained(tool, ctx_for) -> None:
    result = tool.run(ctx_for("token-bob"), {})
    assert result.error == "no_published_results"
    assert "Academic Section has published" in result.message
