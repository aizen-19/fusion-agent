"""A "what needs my attention" digest, built from the read-only tools.

No model writes it. Fixed sentence templates turn the tools' own fields into lines, so it is
instant, costs nothing, sends no student data to any model and cannot invent a figure. Every
line says where it came from. A section Fusion cannot answer is listed as unavailable instead
of being guessed.

It runs only while the student is present, with their own token. It cannot run on a
schedule: that would mean keeping every student's token on a server.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from fusion_agent.tools.account import GET_UNREAD_COUNT
from fusion_agent.tools.base import Tool, ToolContext, ToolResult
from fusion_agent.tools.extra_reads import GET_SWAYAM_REQUESTS
from fusion_agent.tools.planning import GET_GRADUATION_OUTLOOK, GET_UPCOMING_DEADLINES
from fusion_agent.tools.requests_status import (
    GET_ADD_REQUESTS,
    GET_DROP_REQUESTS,
    GET_REPLACEMENT_REQUESTS,
)

DEADLINE_DAYS = 14
SOON_DAYS = 3                 # a deadline this close is marked "soon"
RECENT_DECISION_DAYS = 14     # approved or rejected requests newer than this are mentioned
MAX_ITEMS_PER_KIND = 6

_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


@dataclass(frozen=True)
class DigestItem:
    kind: str       # deadline | request | notification | progress | warning
    urgency: str    # soon | normal | info
    text: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "urgency": self.urgency, "text": self.text}


@dataclass(frozen=True)
class Digest:
    today: date
    items: tuple[DigestItem, ...]
    unavailable: tuple[tuple[str, str], ...]   # (section, plain reason)
    auth_failed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"today": self.today.isoformat(),
                "items": [i.as_dict() for i in self.items],
                "unavailable": [{"section": s, "reason": r} for s, r in self.unavailable]}


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _nice(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _plural_credits(n: float) -> str:
    return f"{n:g} credit" if n == 1 else f"{n:g} credits"


def _deadline_items(data: dict[str, Any]) -> list[DigestItem]:
    out = []
    for event in data.get("events", [])[:MAX_ITEMS_PER_KIND]:
        end = _day(event.get("to_date"))
        start = _day(event.get("from_date"))
        name = event.get("description", "An event")
        if event.get("status") == "ongoing":
            left = event.get("days_left")
            if isinstance(left, int) and end is not None:
                when = "ends today" if left == 0 else f"ends in {_plural(left, 'day')} ({_nice(end)})"
                soon = left <= SOON_DAYS
            else:
                when, soon = "is on now", False
        else:
            starts = event.get("starts_in_days")
            if isinstance(starts, int) and start is not None:
                when = (f"starts tomorrow ({_nice(start)})" if starts == 1
                        else f"starts in {_plural(starts, 'day')} ({_nice(start)})")
                soon = starts <= SOON_DAYS
            else:
                when, soon = "is coming up", False
        out.append(DigestItem("deadline", "soon" if soon else "normal",
                              f"{name}: {when}."))
    return out


def _request_items(label: str, data: dict[str, Any], today: date) -> list[DigestItem]:
    out = []
    pending, decided = [], []
    for row in data.get("requests", []):
        status = str(row.get("status", "")).upper()
        if status == "PENDING":
            pending.append(row)
        else:
            when = _day(row.get("processed_at"))
            if when is not None and 0 <= (today - when).days <= RECENT_DECISION_DAYS:
                decided.append((status, row, when))

    def course(row: dict[str, Any]) -> str:
        c = row.get("course") or row.get("new_course") or {}
        return f"{c.get('code', '?')} {c.get('name', '')}".strip()

    if pending:
        names = ", ".join(course(r) for r in pending[:3])
        more = f" and {len(pending) - 3} more" if len(pending) > 3 else ""
        out.append(DigestItem("request", "normal",
                              f"{_plural(len(pending), label + ' request')} still pending: "
                              f"{names}{more}."))
    for status, row, when in decided[:MAX_ITEMS_PER_KIND]:
        out.append(DigestItem("request", "info",
                              f"Your {label} request for {course(row)} was "
                              f"{status.lower()} on {_nice(when)}."))
    return out


def _progress_items(data: dict[str, Any]) -> list[DigestItem]:
    out = []
    parts = []
    cgpa = data.get("cgpa")
    if isinstance(cgpa, (int, float)):
        parts.append(f"CGPA {cgpa:g}")
    credits = data.get("degree_credits")
    if isinstance(credits, dict) and isinstance(credits.get("remaining"), (int, float)):
        parts.append(f"{_plural_credits(credits['remaining'])} remaining of "
                     f"{credits.get('required', '?'):g}"
                     if isinstance(credits.get("required"), (int, float))
                     else f"{_plural_credits(credits['remaining'])} remaining")
    left = data.get("semesters_after_current")
    if isinstance(left, int):
        parts.append(f"{_plural(left, 'semester')} after this one")
    if parts:
        out.append(DigestItem("progress", "info", "Progress: " + ", ".join(parts) + "."))
    if data.get("pre_registration_done") is False and left != 0:   # none after the last semester
        out.append(DigestItem("progress", "normal",
                              "Fusion shows your pre-registration as not done."))
    for warning in data.get("warnings", []) or []:
        out.append(DigestItem("warning", "normal", str(warning)))
    return out


def build_digest(ctx: ToolContext) -> Digest:
    today = ctx.today()
    items: list[DigestItem] = []
    unavailable: list[tuple[str, str]] = []
    auth_failed = False

    def run(section: str, tool: Tool) -> dict[str, Any] | None:
        nonlocal auth_failed
        result = tool.run(ctx, {})
        if result.ok and isinstance(result.data, dict):
            return result.data
        if result.error == "session_expired":
            auth_failed = True
        unavailable.append((section, result.message or "Fusion could not answer this."))
        return None

    deadlines = run("deadlines", _with_window(GET_UPCOMING_DEADLINES))
    if deadlines is not None:
        found = _deadline_items(deadlines)
        items.extend(found or [DigestItem("deadline", "info",
                                          f"No calendar events in the next {DEADLINE_DAYS} days.")])
    for label, tool in (("drop", GET_DROP_REQUESTS), ("add", GET_ADD_REQUESTS),
                        ("replacement", GET_REPLACEMENT_REQUESTS),
                        ("Swayam", GET_SWAYAM_REQUESTS)):
        data = run(f"{label} requests", tool)
        if data is not None:
            items.extend(_request_items(label, data, today))
    if not any(i.kind == "request" for i in items) and not any(
            s.endswith("requests") for s, _ in unavailable):
        items.append(DigestItem("request", "info",
                                "No pending requests and no decisions in the last "
                                f"{RECENT_DECISION_DAYS} days."))
    unread = run("notifications", GET_UNREAD_COUNT)
    if unread is not None and isinstance(unread.get("unread_notifications"), int):
        n = unread["unread_notifications"]
        items.append(DigestItem("notification", "normal" if n else "info",
                                f"You have {_plural(n, 'unread notification')} in Fusion."
                                if n else "No unread notifications."))
    outlook = run("progress", GET_GRADUATION_OUTLOOK)
    if outlook is not None:
        items.extend(_progress_items(outlook))

    order = {"soon": 0, "normal": 1, "info": 2}
    items.sort(key=lambda i: order[i.urgency])          # stable: keeps section order inside
    return Digest(today, tuple(items), tuple(unavailable), auth_failed)


def _with_window(tool: Tool) -> Tool:
    """The deadlines tool with this digest's own window, without changing the tool itself."""
    def handler(ctx: ToolContext, _args: Mapping[str, Any]) -> ToolResult:
        return tool.handler(ctx, {"days": DEADLINE_DAYS})
    return Tool(name=tool.name, description=tool.description, input_schema=_NO_ARGS,
                handler=handler, read_only=True, ug_only=tool.ug_only)


def _digest_tool(ctx: ToolContext, _args: Mapping[str, Any]) -> ToolResult:
    digest = build_digest(ctx)
    if digest.auth_failed:
        return ToolResult.failure("session_expired",
                                  "Your Fusion session has expired. Please sign in again.")
    return ToolResult.success(digest.as_dict())


GET_DIGEST = Tool(
    name="get_my_digest",
    description=("A summary of what needs the student's attention: deadlines in the next 14 "
                 "days, pending and recently decided requests, unread notifications, and "
                 "progress towards graduation. Use it for 'what's new?', 'what do I need to "
                 "do?' or 'anything I should know?'. Report the lines as they are."),
    input_schema=_NO_ARGS,
    handler=_digest_tool,
    read_only=True,
)

__all__ = ["GET_DIGEST", "Digest", "DigestItem", "build_digest"]
