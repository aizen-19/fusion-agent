"""CGPA (the ERP calls it CPI) and the latest semester's SPI.

Confirmed against the ERP source (`examination/api/views.py`, `urls.py`):

* `GET  /examination/api/student/result_semesters/` lists the semesters the
  signed-in student has grades for (filtered by `request.user.username`).
* `POST /examination/api/check_result/` returns SPI/CPI for ONE semester of the
  signed-in student, only if that semester's result is announced and published
  to them. It also uses `request.user.username`. It only reads, although it is
  a POST, so the client retries it like a GET.

The semester numbers and types sent come from the ERP's own list, never from the
model, so the tool still takes no arguments and cannot be aimed at anyone else.
Not yet run against the live ERP.
"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

SEMESTERS_PATH = "/examination/api/student/result_semesters/"
RESULT_PATH = "/examination/api/check_result/"
MAX_SEMESTERS_TRIED = 3  # newest first; stops at the first one with a published result
MAX_HISTORY_SEMESTERS = 12  # one read per semester, so keep it bounded


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return round(float(Decimal(str(value))), 2)
    except (InvalidOperation, ValueError):
        return None


def _semesters(payload: Any) -> list[tuple[int, str]]:
    raw = payload.get("semesters") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise ErpBadResponse("Unexpected semester list shape.")
    found: list[tuple[int, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        number, kind = item.get("semester_no"), item.get("semester_type")
        if isinstance(number, int) and not isinstance(number, bool) and isinstance(kind, str):
            found.append((number, kind))
    return sorted(set(found), reverse=True)


def _cgpa(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    semesters = _semesters(ctx.erp.get_json(SEMESTERS_PATH, ctx.token))
    for number, kind in semesters[:MAX_SEMESTERS_TRIED]:
        result = ctx.erp.post_json(
            RESULT_PATH, ctx.token, {"semester_no": number, "semester_type": kind},
            read_only=True)
        if not isinstance(result, dict):
            raise ErpBadResponse("Unexpected result shape.")
        if result.get("success") is not True:
            continue  # "Results not announced yet": try the previous semester
        cgpa = _number(result.get("cpi"))
        if cgpa is None:
            raise ErpBadResponse("Result had no CPI.")
        return ToolResult.success({
            "cgpa": cgpa,
            "as_of_semester": {
                "number": number, "type": kind,
                "spi": _number(result.get("spi")),
                "credits_this_semester": _number(result.get("su")),
                "total_credits": _number(result.get("tu")),
            },
        })
    return ToolResult.failure(
        "no_published_results",
        "Fusion has no published results for your account yet, so there is no CGPA to show. "
        "It only shows results the Academic Section has published, so grades you already "
        "know about may not appear here yet.")


def _history(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    semesters = sorted(_semesters(ctx.erp.get_json(SEMESTERS_PATH, ctx.token)))
    rows: list[dict[str, Any]] = []
    for number, kind in semesters[:MAX_HISTORY_SEMESTERS]:
        result = ctx.erp.post_json(
            RESULT_PATH, ctx.token, {"semester_no": number, "semester_type": kind},
            read_only=True)
        if not isinstance(result, dict):
            raise ErpBadResponse("Unexpected result shape.")
        if result.get("success") is not True:
            continue  # not announced yet: leave it out rather than guess
        rows.append({
            "semester": number, "type": kind,
            "spi": _number(result.get("spi")),
            "cpi_after_this_semester": _number(result.get("cpi")),
            "credits_this_semester": _number(result.get("su")),
        })
    if not rows:
        return ToolResult.failure(
            "no_published_results",
            "Fusion has no published results for your account yet, so there is no SPI to show. "
            "It only shows results the Academic Section has published, so grades you already "
            "know about may not appear here yet.")
    return ToolResult.success({
        "semesters": rows,
        "latest_cgpa": rows[-1]["cpi_after_this_semester"],
        "note": "Only semesters whose results are published are listed.",
    })


GET_CGPA = Tool(
    name="get_my_cgpa",
    description=(
        "Get the signed-in student's CGPA (also called CPI) and the SPI of the latest "
        "semester whose result has been published. Takes no arguments; it always refers "
        "to the current user. For the SPI of every semester use get_my_spi_history."),
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_cgpa,
    not_found_message="No student record was found for your account, so there is no CGPA.",
)

GET_SPI_HISTORY = Tool(
    name="get_my_spi_history",
    description=(
        "Get the signed-in student's SPI for every semester whose result has been published "
        "(with the CGPA after each). Use it when asked about a particular semester's SPI or "
        "the trend over semesters. Takes no arguments; it always refers to the current user."),
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    handler=_history,
    not_found_message="No student record was found for your account, so there are no results.",
)
