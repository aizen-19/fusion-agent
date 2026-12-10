"""The signed-in student's pre-registration choices for the NEXT semester.

Confirmed against the ERP source (`academic_procedures/api/views.py`,
`get_preregistration_data`, route `stu/preregistration/`):

* student role only, and blocked for PG/PhD (`block_pg_phd`, 403);
* reads `request.user`'s own student record; the target semester is chosen by the ERP;
* if pre-registration is done, it answers `{"message": "Already registered", "data":
  [slot...], "backlog_data": [...]}` where each slot lists ALL its course choices and the
  chosen ones carry a non-empty `priority`;
* if not done, it answers a plain list of the slots/options (or a 400 when not eligible).

Only the courses the student ranked are passed on, grouped by slot and sorted by priority,
never the full option lists. They are PREFERENCES (several can be ranked per slot), not a
final timetable. Not yet run live.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

PREREGISTRATION_PATH = "/academic-procedures/api/stu/preregistration/"
MAX_SLOTS = 40
MAX_CHOICES = 30


def _s(value: Any, limit: int) -> str | None:
    return clean_text(value, limit) if isinstance(value, str) and value.strip() else None


def _rank(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _ranked(slot: Any) -> dict[str, Any] | None:
    """One slot with only the courses the student ranked, best rank first."""
    if not isinstance(slot, dict) or not isinstance(slot.get("course_choices"), list):
        return None
    picked = []
    for choice in slot["course_choices"][:MAX_CHOICES]:
        if not isinstance(choice, dict) or choice.get("priority") in ("", None):
            continue
        credits = choice.get("credits")
        picked.append({
            "priority": _rank(choice.get("priority")),
            "code": _s(choice.get("code"), 20),
            "name": _s(choice.get("name"), 100),
            "credits": credits if isinstance(credits, int | float)
            and not isinstance(credits, bool) else None,
        })
    if not picked:
        return None
    picked.sort(key=lambda c: (c["priority"] is None, c["priority"] or 0))
    return {"slot": _s(slot.get("slot_name"), 80), "ranked_choices": picked}


def _backlog(row: Any) -> dict[str, Any] | None:
    choices = row.get("course_choices") if isinstance(row, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    return {"slot": _s(row.get("slot_name"), 80), "code": _s(choices[0].get("code"), 20),
            "name": _s(choices[0].get("name"), 100)}


def _preregistration(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(PREREGISTRATION_PATH, ctx.token)
    if isinstance(payload, list):  # not pre-registered yet: the ERP sends the options
        return ToolResult.success({
            "pre_registered": False,
            "note": "You have not completed pre-registration for the next semester yet."})
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ErpBadResponse("Unexpected pre-registration shape.")
    slots = [r for r in (_ranked(x) for x in payload["data"][:MAX_SLOTS]) if r]
    backlog_rows = payload.get("backlog_data")
    backlog = [b for b in (_backlog(r) for r in backlog_rows[:MAX_SLOTS]) if b] \
        if isinstance(backlog_rows, list) else []
    semester = next((s.get("semester") for s in payload["data"] if isinstance(s, dict)), None)
    return ToolResult.success({
        "pre_registered": True,
        "next_semester_number": semester if isinstance(semester, int) else None,
        "slots": slots,
        "backlog_courses": backlog,
        "note": ("Each slot lists the courses you ranked, best (priority 1) first. These are "
                 "your pre-registration preferences. Do not add up their credits or call them "
                 "your final courses; Fusion decides the final allocation."),
    })


GET_PREREGISTRATION = Tool(
    name="get_my_preregistration",
    ug_only=True,
    description=(
        "Get the signed-in student's PRE-registration choices for the upcoming (next) semester, "
        "grouped by slot, each with its priority rank (a slot can have several ranked choices; "
        "these are preferences, not the final allocation). Use this for questions about the "
        "next semester, e.g. 'what did I pre-register for?'. Takes no arguments."),
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_preregistration,
    not_found_message="No student record or next semester was found for your account.",
)
