"""Two more student-only read tools, confirmed against the ERP source.

* `stu/swayam/requests/` (`student_swayam_requests`): student role only, blocked for PG/PhD,
  scoped to `request.user`, current session. Answers `{"requests": [...]}`. The optional
  `request_type` filter is deliberately not used.
* `stu/course_reg/semesters/` (`student_registration_semesters_view`): student role only,
  uses `request.user.username`. Answers `{"success": true, "semesters": [{semester_no,
  semester_type, label}]}`: the semesters the student has registrations in.

Neither takes an argument. Not yet run against the live ERP.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

SWAYAM_PATH = "/academic-procedures/api/stu/swayam/requests/"
SEMESTERS_PATH = "/academic-procedures/api/stu/course_reg/semesters/"
MAX_ITEMS = 30
_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


def _s(value: Any, limit: int) -> str | None:
    return clean_text(value, limit) if isinstance(value, str) and value.strip() else None


def _course(value: Any) -> dict[str, str | None] | None:
    if not isinstance(value, dict):
        return None
    return {"code": _s(value.get("code"), 20), "name": _s(value.get("name"), 100)}


def _swayam(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(SWAYAM_PATH, ctx.token)
    if not isinstance(payload, dict) or not isinstance(payload.get("requests"), list):
        raise ErpBadResponse("Unexpected Swayam request shape.")
    items = []
    for row in payload["requests"][:MAX_ITEMS]:
        if not isinstance(row, dict) or _s(row.get("status"), 40) is None:
            continue
        slot = row.get("slot")
        items.append({
            "type": _s(row.get("request_type"), 40),
            "status": _s(row.get("status"), 40),
            "old_course": _course(row.get("old_course")),
            "new_course": _course(row.get("new_course")),
            "slot": _s(slot.get("name"), 80) if isinstance(slot, dict) else None,
            "submitted_at": _s(row.get("submitted_at"), 40),
            "processed_at": _s(row.get("processed_at"), 40),
        })
    data: dict[str, Any] = {"requests": items, "count": len(items)}
    if not items:
        data["note"] = "You have no Swayam requests for the current semester."
    return ToolResult.success(data)


def _semesters(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(SEMESTERS_PATH, ctx.token)
    if not isinstance(payload, dict) or not isinstance(payload.get("semesters"), list):
        raise ErpBadResponse("Unexpected semester list shape.")
    rows = []
    for row in payload["semesters"][:MAX_ITEMS]:
        number = row.get("semester_no") if isinstance(row, dict) else None
        if isinstance(number, int) and not isinstance(number, bool):
            rows.append({"semester": number, "type": _s(row.get("semester_type"), 30),
                         "label": _s(row.get("label"), 60)})
    return ToolResult.success({"semesters_with_registrations": rows})


GET_SWAYAM_REQUESTS = Tool(
    name="get_my_swayam_requests",
    ug_only=True,
    description=("Get the status of the signed-in student's own Swayam course requests for the "
                 "current semester (type, old and new course, slot, status, dates). Takes no "
                 "arguments."),
    input_schema=_NO_ARGS, handler=_swayam,
    not_found_message="No student record was found for your account.")

GET_REGISTRATION_SEMESTERS = Tool(
    name="get_my_registration_semesters",
    description=("List the semesters in which the signed-in student has course registrations "
                 "(semester number, type, label). Takes no arguments. Use it to answer which "
                 "semesters are registered, then get_my_registered_courses for one of them."),
    input_schema=_NO_ARGS, handler=_semesters,
    not_found_message="No student record was found for your account.")
