"""Credit summary: the same numbers the Fusion dashboard shows.

Source endpoint (confirmed live and in the ERP source):
    GET /examination/api/student/credit_summary/
which serves the signed-in student only, and only semesters whose result is
announced. The arithmetic below is a port of Fusion-client `src/lib/credits.js`
so the agent can never disagree with the dashboard.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

CREDIT_SUMMARY_PATH = "/examination/api/student/credit_summary/"

NON_EARNING_GRADES = frozenset({"F", "I", "X", "AU", "CD", "—"})
SWAYAM_CREDIT_CAP = Decimal(6)
DEGREE_CREDIT_REQUIREMENT = Decimal(148)

_GRADE_POINTS = {
    "O": 1.0, "A+": 1.0, "A": 0.9, "B+": 0.8, "B": 0.7,
    "C+": 0.6, "C": 0.5, "D+": 0.4, "D": 0.3, "F": 0.2, "S": 0.0,
}

_ZERO = Decimal(0)


def _dec(value: Any) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return _ZERO
    return d if d.is_finite() else _ZERO


def _is_earning(grade: Any) -> bool:
    return bool(grade) and grade not in NON_EARNING_GRADES


def _bucket(course: Mapping[str, Any]) -> str:
    if str(course.get("code") or "").upper().startswith("SW"):
        return "swayam"
    remark = course.get("remark") or "Regular"
    return "backlog_improvement" if remark in ("Backlog", "Improvement") else "regular"


def _grade_points(grade: Any) -> float:
    key = str(grade or "").strip()
    if key in _GRADE_POINTS:
        return _GRADE_POINTS[key]
    try:
        number = float(key)
    except ValueError:
        return -1.0
    return number / 10 if math.isfinite(number) else -1.0


def _num(d: Decimal) -> int | float:
    return int(d) if d == d.to_integral_value() else float(d)


def compute_credit_summary(semesters: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Totals and per-semester rows, mirroring computeCreditSummary() in the client."""
    totals = {"earned": _ZERO, "regular": _ZERO, "backlog_improvement": _ZERO, "swayam": _ZERO}
    credited: dict[str, tuple[Any, Decimal]] = {}
    rows = []

    for sem in semesters:
        if sem.get("is_registered_only"):
            continue
        row = {"earned": _ZERO, "regular": _ZERO, "backlog_improvement": _ZERO, "swayam": _ZERO}
        for course in sem.get("courses") or []:
            if not _is_earning(course.get("grade")):
                continue
            credits = _dec(course.get("credits"))
            bucket = _bucket(course)
            row["earned"] += credits
            row[bucket] += credits
            totals[bucket] += credits

            if course.get("superseded"):
                continue
            key = str(course.get("code") or "").upper()
            kept = credited.get(key)
            if kept is None or _grade_points(course.get("grade")) > _grade_points(kept[0]):
                credited[key] = (course.get("grade"), credits)

        rows.append({"semester": str(sem.get("label") or ""),
                     **{k: _num(v) for k, v in row.items()}})

    totals["earned"] = sum((c for _, c in credited.values()), _ZERO)
    return {"semesters": rows, "totals": totals}


def _handler(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(CREDIT_SUMMARY_PATH, ctx.token)
    if (not isinstance(payload, dict) or payload.get("success") is not True
            or not isinstance(payload.get("semesters"), list)):
        raise ErpBadResponse("Unexpected credit summary shape.")

    summary = compute_credit_summary(payload["semesters"])
    totals = summary["totals"]
    category = payload.get("programme_category")

    data: dict[str, Any] = {
        "totals": {k: _num(v) for k, v in totals.items()},
        "semesters": summary["semesters"],
        "semesters_with_published_results": len(summary["semesters"]),
        "programme_category": category if isinstance(category, str) else None,
        "note": "Only semesters whose results are published are included.",
    }

    if category == "UG":  # the dashboard shows this line for UG students only
        above_cap = max(_ZERO, totals["swayam"] - SWAYAM_CREDIT_CAP)
        toward_degree = totals["earned"] - above_cap
        remaining = DEGREE_CREDIT_REQUIREMENT - toward_degree
        data["degree"] = {
            "required": _num(DEGREE_CREDIT_REQUIREMENT),
            "counted_toward_degree": _num(toward_degree),
            "remaining": _num(max(_ZERO, remaining)),
            "completed": remaining <= 0,
        }
    return ToolResult.success(data)


GET_CREDIT_SUMMARY = Tool(
    name="get_credit_summary",
    description=(
        "Get the signed-in student's credit summary: credits earned, regular, "
        "backlog/improvement and Swayam credits, per semester and in total, plus "
        "credits remaining for the degree (UG students). Takes no arguments; it "
        "always refers to the current user."),
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_handler,
    not_found_message="No student record was found for your account, so there is no credit summary.",
)


MAX_SEMESTERS_LISTED = 12
MAX_COURSES_PER_SEMESTER = 15


def _courses_handler(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    """Every course in the student's published semesters, with its grade.

    Same endpoint and same published-results gate as the credit summary. `earned` uses
    the dashboard's rule (F, I, X, AU, CD and "-" earn nothing), so "completed" here
    means the same as it does on Fusion.
    """
    payload = ctx.erp.get_json(CREDIT_SUMMARY_PATH, ctx.token)
    if (not isinstance(payload, dict) or payload.get("success") is not True
            or not isinstance(payload.get("semesters"), list)):
        raise ErpBadResponse("Unexpected credit summary shape.")

    semesters: list[dict[str, Any]] = []
    for sem in payload["semesters"]:
        if not isinstance(sem, dict) or sem.get("is_registered_only"):
            continue  # registered but not graded yet
        courses = []
        for course in (sem.get("courses") or [])[:MAX_COURSES_PER_SEMESTER]:
            if not isinstance(course, dict):
                continue
            courses.append({
                "code": clean_text(str(course.get("code") or ""), 20),
                "name": clean_text(str(course.get("name") or ""), 100),
                "credits": _num(_dec(course.get("credits"))),
                "grade": clean_text(str(course.get("grade") or ""), 5),
                "earned_credits": _is_earning(course.get("grade")),
                "kind": clean_text(str(course.get("remark") or "Regular"), 20),
                "replaced_by_better_attempt": bool(course.get("superseded")),
            })
        semesters.append({"semester": clean_text(str(sem.get("label") or ""), 40),
                          "courses": courses})
        if len(semesters) >= MAX_SEMESTERS_LISTED:
            break

    return ToolResult.success({
        "semesters": semesters,
        "note": ("Only semesters whose results are published are listed. "
                 "earned_credits is false for grades such as F, I, X, AU and CD."),
    })


GET_COMPLETED_COURSES = Tool(
    name="get_my_completed_courses",
    description=(
        "Get the courses from the signed-in student's semesters with published results: "
        "code, name, credits, grade, and whether credits were earned, grouped by semester. "
        "Use it for questions like which courses were completed, what grade was got in a "
        "course, or which courses were failed or are backlogs. Takes no arguments; it "
        "always refers to the current user."),
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_courses_handler,
    not_found_message="No student record was found for your account, so there are no courses.",
)
