"""The shape every agent tool shares.

Two rules are enforced here, once, instead of being left to each tool:

* A tool only ever sees the signed-in user's own token. No tool takes a user id
  from the model, so the model cannot ask for someone else's data.
* Every ERP failure becomes a short, plain result the model can relay. A 403 or
  404 is an answer ("your role can't do that"), not a crash.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fusion_agent.erp import (
    ErpAuthError,
    ErpBadResponse,
    ErpClient,
    ErpError,
    ErpForbidden,
    ErpNotFound,
    ErpRejected,
    ErpUnavailable,
)
from fusion_agent.safe_text import clean_text

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist() -> date:
    return datetime.now(IST).date()


@dataclass(frozen=True)
class ToolContext:
    erp: ErpClient
    token: str = field(repr=False)
    today: Callable[[], date] = today_ist


@dataclass(frozen=True)
class PendingAction:
    """A change the model has proposed. Nothing has happened yet: a person must press
    Confirm, and the server then runs `executor` with exactly these arguments."""
    executor: str
    args: Mapping[str, Any]
    summary: str


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: dict[str, Any] | None = None
    error: str | None = None
    message: str = ""
    pending: PendingAction | None = None

    @classmethod
    def success(cls, data: dict[str, Any]) -> ToolResult:
        return cls(ok=True, data=data)

    @classmethod
    def failure(cls, error: str, message: str) -> ToolResult:
        return cls(ok=False, error=error, message=message)

    def to_payload(self) -> dict[str, Any]:
        if self.ok:
            return {"ok": True, "data": self.data}
        return {"ok": False, "error": self.error, "message": self.message}


Handler = Callable[[ToolContext, Mapping[str, Any]], ToolResult]


@dataclass(frozen=True)
class ActionExecutor:
    """Runs a confirmed action. Never given to the model: only the confirm endpoint calls it.
    The shipped build registers none; see examples/confirm_before_act/."""
    name: str
    run: Callable[[ToolContext, Mapping[str, Any]], ToolResult]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    read_only: bool = True
    ug_only: bool = False
    not_found_message: str = "That record was not found for your account."

    def spec(self) -> dict[str, Any]:
        """What the model is shown: name, description and JSON schema only."""
        return {"name": self.name, "description": self.description,
                "input_schema": self.input_schema}

    def run(self, ctx: ToolContext, args: Mapping[str, Any] | None) -> ToolResult:
        args = dict(args or {})
        problem = self._check_args(args)
        if problem:
            return ToolResult.failure("invalid_arguments", problem)
        try:
            return self.handler(ctx, args)
        except ErpAuthError:
            return ToolResult.failure(
                "session_expired", "Your Fusion session has expired. Please sign in again.")
        except ErpForbidden:
            if self.ug_only:
                return ToolResult.failure(
                    "not_permitted",
                    "Fusion only offers this to UG students, so it is not available for "
                    "your account.")
            return ToolResult.failure(
                "not_permitted", "Your role does not have access to this in Fusion.")
        except ErpRejected as exc:
            if self.read_only:
                # Fusion's own wording is for its own pages; do not pass it to students.
                return ToolResult.failure(
                    "rejected", "Fusion could not provide this for your account right now. "
                    "It may not apply to your enrolment status.")
            return ToolResult.failure(
                "rejected", clean_text(exc.message, 200) or "Fusion refused that request.")
        except ErpNotFound:
            return ToolResult.failure("not_found", self.not_found_message)
        except ErpUnavailable:
            return ToolResult.failure(
                "erp_unavailable", "Fusion is not responding right now. Try again shortly.")
        except ErpBadResponse:
            return ToolResult.failure(
                "bad_response", "Fusion returned something unexpected, so I can't answer that.")
        except ErpError:
            return ToolResult.failure("erp_error", "Fusion could not complete that request.")

    def _check_args(self, args: dict[str, Any]) -> str:
        properties = self.input_schema.get("properties", {})
        unknown = sorted(set(args) - set(properties))
        if unknown:
            return f"Unknown argument(s): {', '.join(unknown)}."
        missing = [k for k in self.input_schema.get("required", []) if k not in args]
        if missing:
            return f"Missing argument(s): {', '.join(missing)}."
        return ""
