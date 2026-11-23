"""Which courses the signed-in student is registered for this semester.

Confirmed against the ERP source (`academic_procedures/api/views.py`,
`course_registration_view`, route `stu/current_courseregistration/`):

* only the student role may call it (`@role_required(['student'])`);
* it reads `request.user`'s own student record;
* it also accepts `semester` and `semester_type` query parameters. The tool offers an
  optional whole-number `semester` (1-12), which is how Fusion shows a pre-registered next
  semester. The type is worked out from that number (odd/even), never typed by the model, and
  the ERP still only ever returns the signed-in student's own rows.

The ERP serialises the whole Course and registration rows (`fields = '__all__'`).
Only a short allow-list is passed on: course code, name, credits and any
replacement. Not yet run against the live ERP.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

REGISTRATION_PATH = "/academic-procedures/api/stu/current_courseregistration/"
MAX_COURSES = 30
MAX_SEMESTER = 12


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _course(row: Any) -> dict[str, Any] | None:
    course = row.get("course_id") if isinstance(row, dict) else None
    if not isinstance(course, dict):
        return None
    code, name = course.get("code"), course.get("name")
    if not isinstance(code, str) or not isinstance(name, str):
        return None
    replaced = row.get("replaced_by")
    return {
        "code": clean_text(code, 20),
        "name": clean_text(name, 100),
        "credits": _int(course.get("credit")),
        "replaced_by": [clean_text(str(r.get("code", "")), 20) for r in replaced[:5]
                        if isinstance(r, dict)] if isinstance(replaced, list) else [],
    }


def _registered(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    params: dict[str, str] | None = None
    if "semester" in args:
        number = args["semester"]
        if isinstance(number, bool) or not isinstance(number, int) \
                or not 1 <= number <= MAX_SEMESTER:
            return ToolResult.failure(
                "invalid_arguments", f"semester must be a whole number from 1 to {MAX_SEMESTER}.")
        params = {"semester": str(number),
                  "semester_type": "Odd Semester" if number % 2 else "Even Semester"}
    payload = ctx.erp.get_json(REGISTRATION_PATH, ctx.token, params)
    if not isinstance(payload, dict) or not isinstance(payload.get("reg_data"), list):
        raise ErpBadResponse("Unexpected registration shape.")
    courses = [c for c in (_course(r) for r in payload["reg_data"][:MAX_COURSES]) if c]
    total = sum(c["credits"] for c in courses if isinstance(c["credits"], int))
    data: dict[str, Any] = {
        "semester_number": _int(payload.get("sem_no")),
        "semester_type": payload.get("semester_type")
        if isinstance(payload.get("semester_type"), str) else None,
        "courses": courses,
        "total_credits": total,
    }
    message = payload.get("message")
    if isinstance(message, str) and message:
        data["note"] = clean_text(message, 200)
    if not courses:
        data["note"] = data.get("note") or (
            "No registered courses were found for this semester. Registration may not be "
            "open or completed yet.")
    return ToolResult.success(data)


GET_REGISTERED_COURSES = Tool(
    name="get_my_registered_courses",
    description=(
        "Get the courses the signed-in student is registered for (code, name, credits, and any "
        "replacement). Without arguments it means the current semester. If the student asks "
        "about a specific semester, such as the next one they have pre-registered for, pass "
        "its number as `semester`. It always refers to the current user."),
    input_schema={"type": "object", "properties": {
        "semester": {"type": "integer", "minimum": 1, "maximum": MAX_SEMESTER,
                     "description": "Semester number, e.g. 6. Omit for the current semester."}},
        "additionalProperties": False},
    handler=_registered,
    not_found_message="No student record, or no such semester, was found for your account.",
)
