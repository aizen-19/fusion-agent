"""Planning tools: arithmetic and combination done in code, never by the model.

Three read-only tools built on lookups the agent already has:

* `plan_cgpa_target` - "what SPI do I need to reach CGPA X?". The model supplies only a
  target number (and optionally a credit count); every other figure comes from Fusion.
* `get_graduation_outlook` - one answer that combines credits, this semester's
  registration, the number of semesters left and the next calendar entries.
* `get_upcoming_deadlines` - calendar entries in the next N days, with day counts
  worked out here.

None takes an identity. Figures are estimates built on stated assumptions (CGPA is
weighted by credits; the programme is 8 semesters for UG), and every result says so.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from fusion_agent.erp import ErpBadResponse, ErpError
from fusion_agent.tools.base import Tool, ToolContext, ToolResult
from fusion_agent.tools.credits import GET_CREDIT_SUMMARY
from fusion_agent.tools.preregistration import GET_PREREGISTRATION
from fusion_agent.tools.registration import GET_REGISTERED_COURSES
from fusion_agent.tools.requests_status import CALENDAR_PATH, _event
from fusion_agent.tools.results import GET_CGPA

UG_SEMESTERS = 8
MAX_CREDITS = 150
MAX_DAYS = 60
DEFAULT_DAYS = 14
MAX_EVENTS = 20


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


# ---- what SPI do I need ----------------------------------------------------------------

def required_average_spi(cgpa: float, credits_so_far: float, target: float,
                         credits_ahead: float) -> float:
    """The average SPI over `credits_ahead` that lifts a credit-weighted CGPA to `target`."""
    return (target * (credits_so_far + credits_ahead) - cgpa * credits_so_far) / credits_ahead


def _target(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    target = _number(args.get("target_cgpa"))
    if target is None or not 0 < target <= 10:
        return ToolResult.failure("invalid_arguments",
                                  "target_cgpa must be a number above 0 and at most 10.")
    asked = args.get("credits_ahead")
    if asked is not None and (not _whole(asked) or not 1 <= asked <= MAX_CREDITS):
        return ToolResult.failure("invalid_arguments",
                                  f"credits_ahead must be a whole number from 1 to {MAX_CREDITS}.")

    standing = GET_CGPA.handler(ctx, {})
    if not standing.ok or standing.data is None:
        return standing
    summary = GET_CREDIT_SUMMARY.handler(ctx, {})
    if not summary.ok or summary.data is None:
        return summary
    as_of = standing.data.get("as_of_semester", {})
    cgpa, graded = _number(standing.data.get("cgpa")), _number(as_of.get("total_credits"))
    degree = summary.data.get("degree")
    if cgpa is None or graded is None or graded <= 0:
        raise ErpBadResponse("CGPA or graded credits missing.")
    if asked is not None:
        ahead, basis = float(asked), "the number of credits you gave"
    elif isinstance(degree, dict) and _number(degree.get("required")):
        ahead = max(float(degree["required"]) - graded, 0.0)
        basis = "all degree credits not yet reflected in your CGPA"
    else:
        return ToolResult.failure("not_found", "The degree credit requirement is not available, "
                                  "so say how many credits are still ahead of you.")
    if ahead <= 0:
        return ToolResult.success({"current_cgpa": cgpa, "target_cgpa": target,
                                   "note": "No credits are left to be graded, so the CGPA can no "
                                           "longer change."})
    needed = required_average_spi(cgpa, graded, target, ahead)
    best_cgpa = (cgpa * graded + 10 * ahead) / (graded + ahead)
    worst_cgpa = (cgpa * graded) / (graded + ahead)
    data: dict[str, Any] = {
        "current_cgpa": round(cgpa, 2), "credits_graded_so_far": graded,
        "credits_ahead": ahead, "credits_ahead_basis": basis, "target_cgpa": target,
        "needed_average_spi": round(needed, 2),
        "highest_cgpa_possible": round(best_cgpa, 2),
        "lowest_cgpa_possible": round(worst_cgpa, 2),
        "assumption": "CGPA is the credit-weighted average of SPI. This is an estimate; "
                      "Fusion's own calculation decides the real value.",
    }
    if needed > 10:
        data["verdict"] = "not_reachable"
    elif needed <= 0:
        data["verdict"] = "already_secured"
    else:
        data["verdict"] = "reachable"
    return ToolResult.success(data)


# ---- graduation outlook ------------------------------------------------------------------

def _soft(ctx: ToolContext, tool: Tool) -> dict[str, Any] | None:
    """Run an optional lookup; a failure leaves a gap, never a wrong figure.

    Goes through `Tool.run`, which turns every Fusion refusal (400, 403, 404, 5xx) into a
    plain failed result. Calling the handler directly let one refused optional lookup,
    such as pre-registration for a PG/PhD student, end the whole answer."""
    result = tool.run(ctx, {})
    return result.data if result.ok and result.data else None


def _upcoming(ctx: ToolContext, today: date, days: int) -> list[dict[str, Any]]:
    payload = ctx.erp.get_json(CALENDAR_PATH, ctx.token)
    if not isinstance(payload, dict) or not isinstance(payload.get("calendar_events"), list):
        raise ErpBadResponse("Unexpected calendar shape.")
    horizon = today + timedelta(days=days)
    out = []
    for raw in payload["calendar_events"]:
        event = _event(raw)
        if event is None:
            continue
        start, end = date.fromisoformat(event["from_date"]), date.fromisoformat(event["to_date"])
        if end < today or start > horizon:
            continue
        if start <= today:
            event["status"] = "ongoing"
            event["days_left"] = (end - today).days
        else:
            event["status"] = "upcoming"
            event["starts_in_days"] = (start - today).days
        out.append(event)
    out.sort(key=lambda e: (e["from_date"], e["to_date"]))
    return out[:MAX_EVENTS]


HIGH_CREDITS_PER_SEMESTER = 30  # only a prompt to double-check the programme length


def _split(current_sem: int, remaining: float, credits_now: float) -> dict[str, Any]:
    """Credits per remaining semester, assuming UG_SEMESTERS. Fusion gives no programme length,
    so cases where that assumption looks wrong come back as warnings, not as confident maths."""
    after = max(remaining - credits_now, 0.0)
    warnings: list[str] = []
    out: dict[str, Any] = {"credits_still_needed_after_current_semester": after}
    if current_sem > UG_SEMESTERS:
        out["warnings"] = [(
            f"Fusion shows semester {current_sem}, past the standard {UG_SEMESTERS}, so how many "
            "semesters are left cannot be worked out here. The Academic Section can say.")]
        return out
    left = UG_SEMESTERS - current_sem
    out["semesters_after_current"] = left
    if left > 0:
        average = math.ceil(after / left)
        out["average_credits_per_remaining_semester"] = average
        if average > HIGH_CREDITS_PER_SEMESTER:
            warnings.append(f"{average} credits a semester is a lot. Your programme may be longer "
                            f"than {UG_SEMESTERS} semesters (for example a dual degree), so check.")
    elif after > 0:
        warnings.append(f"Credits are still needed after semester {UG_SEMESTERS}, which is the "
                        "last on the standard plan. Check with the Academic Section.")
    out["assumption"] = (f"The programme is {UG_SEMESTERS} semesters and this semester's "
                         "registered credits will be passed. A dual degree or an extension "
                         "changes this.")
    if warnings:
        out["warnings"] = warnings
    return out


def _outlook(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    summary = GET_CREDIT_SUMMARY.handler(ctx, {})
    if not summary.ok or summary.data is None:
        return summary
    degree = summary.data.get("degree")
    data: dict[str, Any] = {"programme_category": summary.data.get("programme_category")}
    if isinstance(degree, dict):
        data["degree_credits"] = {k: degree.get(k) for k in
                                  ("required", "counted_toward_degree", "remaining", "completed")}
    cgpa = _soft(ctx, GET_CGPA)
    if cgpa:
        data["cgpa"] = cgpa.get("cgpa")
    registered = _soft(ctx, GET_REGISTERED_COURSES)
    current_sem = registered.get("semester_number") if registered else None
    in_progress = registered.get("total_credits") if registered else None
    if registered and _whole(in_progress):
        data["current_semester_registered_credits"] = in_progress
    pre = _soft(ctx, GET_PREREGISTRATION)
    if pre is not None:
        data["pre_registration_done"] = bool(pre.get("pre_registered"))

    remaining = _number(degree.get("remaining")) if isinstance(degree, dict) else None
    if (data["programme_category"] == "UG" and isinstance(current_sem, int)
            and not isinstance(current_sem, bool) and remaining is not None):
        credits_now = float(in_progress) if isinstance(in_progress, int) else 0.0
        data.update(_split(current_sem, remaining, credits_now))
    else:
        data["note"] = "A semester-by-semester split is only worked out for UG students."
    try:
        data["next_calendar_entries"] = _upcoming(ctx, ctx.today(), DEFAULT_DAYS)[:3]
    except ErpError:  # an optional part; the rest of the answer still stands
        data["next_calendar_entries"] = []
    return ToolResult.success(data)


# ---- deadlines ---------------------------------------------------------------------------

def _deadlines(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    days = args.get("days", DEFAULT_DAYS)
    if not _whole(days) or not 1 <= days <= MAX_DAYS:
        return ToolResult.failure("invalid_arguments",
                                  f"days must be a whole number from 1 to {MAX_DAYS}.")
    today = ctx.today()
    events = _upcoming(ctx, today, days)
    data: dict[str, Any] = {"today": today.isoformat(), "window_days": days, "events": events}
    if not events:
        data["note"] = f"The academic calendar has nothing in the next {days} days."
    return ToolResult.success(data)


_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}

PLAN_CGPA_TARGET = Tool(
    name="plan_cgpa_target",
    description=(
        "Work out the average SPI the signed-in student needs over their remaining credits "
        "to reach a target CGPA, and whether it is reachable. The arithmetic is done by the "
        "tool; never calculate it yourself. Give target_cgpa (e.g. 7.5). Optionally give "
        "credits_ahead if the student names a number of credits (e.g. 'next semester, 24 "
        "credits'); otherwise all remaining degree credits are used. The result is an "
        "estimate and says so."),
    input_schema={"type": "object", "properties": {
        "target_cgpa": {"type": "number", "description": "Target CGPA, above 0 and at most 10"},
        "credits_ahead": {"type": "integer", "minimum": 1, "maximum": MAX_CREDITS,
                          "description": "Credits to be graded from now (optional)"}},
        "required": ["target_cgpa"], "additionalProperties": False},
    handler=_target, not_found_message="No student record or published result was found.")

GET_GRADUATION_OUTLOOK = Tool(
    name="get_graduation_outlook",
    description=(
        "One combined picture for 'what do I need to graduate?': degree credits required, "
        "counted and remaining, CGPA, this semester's registered credits, semesters left, "
        "the average credits needed per remaining semester (computed by the tool), whether "
        "pre-registration is done, and the next calendar entries. Takes no arguments."),
    input_schema=_NO_ARGS, handler=_outlook,
    not_found_message="No student record was found for your account.")

GET_UPCOMING_DEADLINES = Tool(
    name="get_upcoming_deadlines",
    description=(
        "Academic calendar entries that are ongoing or start within the next N days "
        "(default 14, at most 60), soonest first, with days left or days until start "
        "worked out by the tool. Use it for 'what is coming up?' and deadline questions."),
    input_schema={"type": "object", "properties": {
        "days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS,
                 "description": "How many days ahead to look (optional, default 14)"}},
        "additionalProperties": False},
    handler=_deadlines, not_found_message="The academic calendar was not found.")
