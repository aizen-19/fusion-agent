"""Who am I, what's my basic profile, how many unread notifications.

All three are confirmed against the ERP source (`globals/api/views.py`) and the
first and third also against the live site. They are read-only and act on the
signed-in user because the identity is the token.

Data minimisation: the ERP's profile endpoint returns date of birth, address and
phone number. None of that is needed to answer questions, and everything the
tool returns is sent to a third-party model, so only a small allow-list passes.

SECURITY NOTE: the ERP also serves `GET /api/profile/<username>/`, which returns
ANY user's profile to any signed-in user. This module never builds that URL, and
no tool accepts a username.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.tools.base import Tool, ToolContext, ToolResult

ME_PATH = "/api/auth/me"
PROFILE_PATH = "/api/profile/"          # no username: always the caller
UNREAD_PATH = "/api/notification/unread-count/"

_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}
_MAX_ROLES = 20


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _me(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(ME_PATH, ctx.token)
    if not isinstance(payload, dict):
        raise ErpBadResponse("Unexpected /me shape.")
    name, roll_no = _str_or_none(payload.get("name")), _str_or_none(payload.get("roll_no"))
    if name is None and roll_no is None:
        raise ErpBadResponse("Unexpected /me shape.")
    roles = payload.get("designation_info")
    roles = [r for r in roles if isinstance(r, str)][:_MAX_ROLES] if isinstance(roles, list) else []
    return ToolResult.success({
        "name": name,
        "roll_number": roll_no,
        "designations": roles,
        "active_role": _str_or_none(payload.get("last_selected_role")),
    })


def _profile(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(PROFILE_PATH, ctx.token)
    profile = payload.get("profile") if isinstance(payload, dict) else None
    if not isinstance(profile, dict):
        raise ErpBadResponse("Unexpected profile shape.")
    department = profile.get("department")
    semester = payload.get("semester_no")
    return ToolResult.success({
        "roll_number": _str_or_none(profile.get("id")),
        "user_type": _str_or_none(profile.get("user_type")),
        "department": _str_or_none(department.get("name")) if isinstance(department, dict) else None,
        "current_semester": semester if isinstance(semester, int) and not isinstance(semester, bool) else None,
        "programme_category": _str_or_none(payload.get("programme_type")),
    })


def _unread(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    payload = ctx.erp.get_json(UNREAD_PATH, ctx.token)
    count = payload.get("count") if isinstance(payload, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ErpBadResponse("Unexpected unread-count shape.")
    return ToolResult.success({"unread_notifications": count})


GET_ME = Tool(
    name="get_my_account",
    description=("Get the signed-in user's name, roll number, designations and currently "
                 "selected role. Takes no arguments."),
    input_schema=_NO_ARGS, handler=_me)

GET_PROFILE_SUMMARY = Tool(
    name="get_my_profile_summary",
    description=("Get the signed-in student's roll number, department, current semester and "
                 "programme category. Takes no arguments. It never returns contact details."),
    input_schema=_NO_ARGS, handler=_profile,
    not_found_message="No profile was found for your account.")

GET_UNREAD_COUNT = Tool(
    name="get_unread_notification_count",
    description="Get how many unread notifications the signed-in user has. Takes no arguments.",
    input_schema=_NO_ARGS, handler=_unread)
