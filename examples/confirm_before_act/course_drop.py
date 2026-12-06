"""EXAMPLE, not part of the shipped build: a confirm-before-act course drop (MOCK ERP ONLY).

Two halves, deliberately separate:

* A *proposal* tool, which the model can call. It checks the request against the
  student's own data and returns a PendingAction. It never talks to a write endpoint.
* An *executor*, which the model can never call. The web layer runs it only after
  the signed-in person presses Confirm, with the arguments stored on the server.

So no prompt, however clever, can make the model change anything: the only path to
the ERP's write endpoint is a human click on an endpoint the model has no access to.

The action is a course DROP REQUEST, shaped like the real ERP (academic_procedures/api/views.py):

* `GET stu/registrations_drop/` lists the caller's own droppable registrations
  (`id`, `slot`, `course`, `course_name`), student role only, blocked for PG/PhD, and it
  refuses outside the drop window;
* `POST stu/drop-course/` with `{"registration_id": <int>}` creates a request that the
  Academic Section must still approve. The ERP checks the registration belongs to the caller.

The model only ever names a course CODE. Our code looks the registration id up in the
student's own list, so the model can never supply an id. Do not point this at the real
ERP without the ERP owners' agreement.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fusion_agent.erp import ErpBadResponse
from fusion_agent.safe_text import clean_text
from fusion_agent.tools import (
    ActionExecutor,
    PendingAction,
    Tool,
    ToolContext,
    ToolRegistry,
    ToolResult,
    read_only_tools,
)

LIST_DROPPABLE_PATH = "/academic-procedures/api/stu/registrations_drop/"
DROP_COURSE_PATH = "/academic-procedures/api/stu/drop-course/"
MAX_REGISTRATIONS = 30


def _droppable(ctx: ToolContext) -> list[dict[str, Any]]:
    payload = ctx.erp.get_json(LIST_DROPPABLE_PATH, ctx.token)
    if not isinstance(payload, list):
        raise ErpBadResponse("Unexpected droppable-registrations shape.")
    rows = []
    for row in payload[:MAX_REGISTRATIONS]:
        if (isinstance(row, dict) and isinstance(row.get("id"), int)
                and not isinstance(row.get("id"), bool)
                and isinstance(row.get("course"), str)):
            rows.append(row)
    return rows


def _propose_drop(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    wanted = clean_text(str(args.get("course_code", "")), 20).upper().replace(" ", "")
    if not wanted:
        return ToolResult.failure("invalid_arguments", "A course code is required.")
    rows = _droppable(ctx)
    match = next((r for r in rows if r["course"].upper().replace(" ", "") == wanted), None)
    if match is None:
        codes = ", ".join(clean_text(r["course"], 20) for r in rows) or "none"
        return ToolResult.failure(
            "not_found",
            f"{clean_text(wanted, 20)} is not among the courses you can ask to drop right now "
            f"(droppable: {codes}). A course with a pending drop or replacement request is "
            "not listed.")
    code = clean_text(match["course"], 20)
    name = clean_text(str(match.get("course_name", "")), 100)
    slot = clean_text(str(match.get("slot", "")), 80)
    summary = (f"Request to DROP {code} - {name}" + (f" (slot: {slot})" if slot else "")
               + ". This only sends a drop request; the Academic Section must still approve it.")
    pending = PendingAction(
        executor="submit_course_drop", args={"registration_id": match["id"]}, summary=summary)
    return ToolResult(
        ok=True,
        data={"status": "awaiting_user_confirmation", "summary": summary,
              "note": "NOTHING has been submitted. The person must press the Confirm "
                      "button shown under your reply. Tell them to review and confirm."},
        pending=pending)


def _submit_drop(ctx: ToolContext, args: Mapping[str, Any]) -> ToolResult:
    # read_only=False: sent exactly once, never retried. If Fusion times out we cannot
    # know whether it was applied, so the web layer tells the person to check first.
    payload = ctx.erp.post_json(DROP_COURSE_PATH, ctx.token,
                                {"registration_id": args.get("registration_id")},
                                read_only=False)
    if not isinstance(payload, dict) or payload.get("status") != "pending":
        raise ErpBadResponse("Unexpected drop-course answer.")
    return ToolResult.success({"request_id": payload.get("request_id"), "status": "pending"})


PROPOSE_DROP = Tool(
    name="propose_course_drop",
    ug_only=True,
    description=(
        "Prepare a request to DROP one of the signed-in student's registered courses. This "
        "does NOT submit anything: it shows the student a summary with a Confirm button, and "
        "even then the Academic Section must approve. Use it only when the student clearly "
        "asks to drop a specific course; if they have not said which, ask first. Pass the "
        "course code, e.g. CS302."),
    input_schema={
        "type": "object",
        "properties": {"course_code": {"type": "string",
                                       "description": "Course code to drop, e.g. CS302"}},
        "required": ["course_code"],
        "additionalProperties": False,
    },
    handler=_propose_drop, read_only=False,
    not_found_message="No student record was found for your account.")

SUBMIT_DROP = ActionExecutor(name="submit_course_drop", run=_submit_drop)

ACTIONS_PROMPT = """\

Exception to "you cannot change anything": you have propose_course_drop. It only \
PREPARES a course drop request. After you call it, tell the student plainly that nothing \
is submitted yet and that they must press Confirm to send it, and that the Academic Section \
still has to approve it. Never say it has been submitted, approved or sent. If they type \
"yes" or "confirm" in chat, that does not send it either: tell them to press the Confirm \
button. If they have not said which course, ask first. You cannot add courses, register, \
or do anything else that changes Fusion.
"""


def demo_registry() -> ToolRegistry:
    """The read-only tools plus the proposal tool, with the executor held back for the
    confirm endpoint. This is the only place a write path is assembled."""
    return ToolRegistry([*read_only_tools(), PROPOSE_DROP], [SUBMIT_DROP])
