"""Academic calendar and the student's own course-change requests.

Confirmed against the ERP source (`academic_procedures/api/views.py`, mounted at
`/academic-procedures/api/`). Not yet run against the live ERP.

* `stu/calendar/student/` - student role only. The calendar is the same for everybody.
  Returns `{"calendar_events": [{id, from_date, to_date, from_time, to_time, description}]}`.
* `stu/drop-requests/`, `stu/add-requests/`, `stu/replacement-requests/` - student role
  only, and blocked for PG/PhD students (`block_pg_phd`, which answers 403). Each returns a
  JSON list of the signed-in student's own requests for the current semester.

None of the tools takes an argument, so the model cannot choose whose requests to read.
Only a short allow-list of fields is passed on; internal ids are dropped.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, timedelta
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

BASE = "/academic-procedures/api/stu/"
CALENDAR_PATH = BASE + "calendar/student/"
DROP_PATH = BASE + "drop-requests/"
ADD_PATH = BASE + "add-requests/"
REPLACEMENT_PATH = BASE + "replacement-requests/"

MAX_EVENTS = 60
MAX_REQUESTS = 30
PAST_DAYS_SHOWN = 30  # the calendar is long; older entries are rarely what was asked

_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


def _text(value: Any, limit: int) -> str | None:
    return clean_text(value, limit) if isinstance(value, str) and value.strip() else None


def _day(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


# ---- calendar -------------------------------------------------------------------------

def _event(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    description = _text(row.get("description"), 300)
    start = _day(row.get("from_date"))
    if description is None or start is None:
        return None
    end = _day(row.get("to_date")) or start
    event: dict[str, Any] = {"from_date": start.isoformat(), "to_date": end.isoformat(),
                             "description": description}
    for key in ("from_time", "to_time"):
        value = _text(row.get(key), 20)
        if value:
            event[key] = value
    return event


def _calendar(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(CALENDAR_PATH, ctx.token)
    if not isinstance(payload, dict) or not isinstance(payload.get("calendar_events"), list):
        raise ErpBadResponse("Unexpected calendar shape.")
    today = ctx.today()
    cutoff = today - timedelta(days=PAST_DAYS_SHOWN)
    events = [e for e in (_event(r) for r in payload["calendar_events"]) if e]
    recent = [e for e in events if date.fromisoformat(e["to_date"]) >= cutoff]
    recent.sort(key=lambda e: (e["from_date"], e["to_date"]))
    shown = recent[:MAX_EVENTS]
    data: dict[str, Any] = {"today": today.isoformat(), "events": shown}
    if len(recent) > len(shown):
        data["note"] = f"Only the first {MAX_EVENTS} upcoming or recent entries are shown."
    elif not shown:
        data["note"] = "The academic calendar has no current or upcoming entries."
    return ToolResult.success(data)


# ---- request lists --------------------------------------------------------------------

def _request(row: Any, kind: str) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    status = _text(row.get("status"), 40)
    if status is None:
        return None
    item: dict[str, Any] = {"status": status, "slot": _text(row.get("slot"), 80)}
    if kind == "replacement":
        item["old_course"] = {"code": _text(row.get("old_course"), 20),
                              "name": _text(row.get("old_course_name"), 100)}
        item["new_course"] = {"code": _text(row.get("new_course"), 20),
                              "name": _text(row.get("new_course_name"), 100)}
    else:
        item["course"] = {"code": _text(row.get("course"), 20),
                          "name": _text(row.get("course_name"), 100)}
        item["processed_at"] = _text(row.get("processed_at"), 40)
    item["semester"] = _text(row.get("semester_type"), 30)
    item["academic_year"] = _text(row.get("academic_year"), 20)
    item["created_at"] = _text(row.get("created_at"), 40)
    return item


def _lister(path: str, kind: str, noun: str) -> Callable[[ToolContext, Mapping[str, Any]], ToolResult]:
    def handler(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
        payload = ctx.erp.get_json(path, ctx.token)
        if not isinstance(payload, list):
            raise ErpBadResponse(f"Unexpected {noun} request shape.")
        items = [i for i in (_request(r, kind) for r in payload[:MAX_REQUESTS]) if i]
        data: dict[str, Any] = {"requests": items, "count": len(items)}
        if not items:
            data["note"] = f"You have no {noun} requests for the current semester."
        return ToolResult.success(data)
    return handler


GET_ACADEMIC_CALENDAR = Tool(
    name="get_academic_calendar",
    description=(
        "Get the institute's academic calendar from Fusion: dated entries such as "
        "registration windows, deadlines, exams and holidays, from the last month onward. "
        "Takes no arguments. Use today's date from the system prompt to say what is upcoming."),
    input_schema=_NO_ARGS,
    handler=_calendar,
    not_found_message="The academic calendar was not found.",
)

GET_DROP_REQUESTS = Tool(
    name="get_my_drop_requests",
    ug_only=True,
    description=(
        "Get the status of the signed-in student's own course DROP requests for the current "
        "semester (course, status such as pending, approved or rejected, when made and "
        "processed). Takes no arguments."),
    input_schema=_NO_ARGS,
    handler=_lister(DROP_PATH, "drop", "course drop"),
    not_found_message="No student record was found for your account.",
)

GET_ADD_REQUESTS = Tool(
    name="get_my_add_requests",
    ug_only=True,
    description=(
        "Get the status of the signed-in student's own ADD-course requests for the current "
        "semester (course, status such as pending, approved or rejected, when made and "
        "processed). Takes no arguments."),
    input_schema=_NO_ARGS,
    handler=_lister(ADD_PATH, "add", "add-course"),
    not_found_message="No student record was found for your account.",
)

GET_REPLACEMENT_REQUESTS = Tool(
    name="get_my_replacement_requests",
    ug_only=True,
    description=(
        "Get the status of the signed-in student's own course REPLACEMENT requests for the "
        "current semester (old course, new course, status, when made). Takes no arguments."),
    input_schema=_NO_ARGS,
    handler=_lister(REPLACEMENT_PATH, "replacement", "course replacement"),
    not_found_message="No student record was found for your account.",
)
