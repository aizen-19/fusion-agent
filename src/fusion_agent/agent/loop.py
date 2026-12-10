"""The agent loop: model proposes tool calls, we run them, the model answers.

Provider-neutral. The loop owns the safety limits (steps, calls per step, input
size, history length) so they hold no matter which model is plugged in.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from fusion_agent.agent.guard import wrap_for_model
from fusion_agent.agent.prompt import SYSTEM_PROMPT
from fusion_agent.agent.verify import evidence_text, unverified_figures
from fusion_agent.llm import LlmClient, LlmError, Message, ToolCall, ToolOutcome
from fusion_agent.tools import PendingAction, ToolContext, ToolRegistry

log = logging.getLogger("fusion_agent.agent")

MAX_USER_CHARS = 2000
MAX_HISTORY_MESSAGES = 30

_LLM_ERROR_REPLIES = {
    "auth": "The assistant's model key isn't working. Please tell the administrator.",
    "rate_limited": "The assistant is busy right now. Please try again in a minute.",
    "unavailable": "The assistant's model service isn't responding. Please try again shortly.",
    "blocked": "I can't answer that one. Try rephrasing your question.",
}
_GENERIC_LLM_REPLY = "Something went wrong on my side, so I can't answer right now."


@dataclass(frozen=True)
class AgentOutcome:
    reply: str
    messages: tuple[Message, ...]
    tools_used: tuple[str, ...]
    stopped: str  # answered | step_limit | llm_error | empty | timeout
    pending: PendingAction | None = None
    # Figures in the reply that no tool result (or the student's own message) contains.
    unverified: tuple[str, ...] = ()
    # Tools that returned data. A lookup that failed is in tools_used but not here.
    tools_ok: tuple[str, ...] = ()
    # Fusion said the token is no longer valid during this question.
    auth_failed: bool = False


def trim_history(messages: list[Message], limit: int = MAX_HISTORY_MESSAGES) -> list[Message]:
    """Keep the most recent messages, never starting on a tool or assistant turn
    (a tool result without its call is invalid for the model)."""
    if len(messages) <= limit:
        return messages
    trimmed = messages[-limit:]
    while trimmed and not (trimmed[0].role == "user" and trimmed[0].text):
        trimmed = trimmed[1:]
    return trimmed


class Agent:
    def __init__(self, llm: LlmClient, registry: ToolRegistry, *, max_steps: int = 5,
                 max_calls_per_step: int = 4, system_prompt: str = SYSTEM_PROMPT):
        self._llm = llm
        self._registry = registry
        self._max_steps = max_steps
        self._max_calls = max_calls_per_step
        self._system = system_prompt

    def respond(self, ctx: ToolContext, history: list[Message], user_text: str, *,
                deadline_seconds: float | None = None) -> AgentOutcome:
        """Answer one question. `deadline_seconds` is checked before every model call and
        every round of lookups, so a slow model or ERP cannot keep a worker for minutes."""
        deadline = None if deadline_seconds is None else time.monotonic() + deadline_seconds
        auth_failed: list[bool] = []
        text = user_text.strip()[:MAX_USER_CHARS]
        messages = trim_history([*history, Message(role="user", text=text)])
        tools_used: list[str] = []
        tools_ok: list[str] = []
        pending: list[PendingAction] = []
        tool_specs = self._registry.specs()
        system = f"{self._system}\nToday's date is {ctx.today().strftime('%A, %d %B %Y')} (IST)."

        for _ in range(self._max_steps):
            if deadline is not None and time.monotonic() >= deadline:
                return self._timed_out(messages, tools_used, tools_ok, auth_failed)
            try:
                turn = self._llm.generate(system=system, messages=messages,
                                          tools=tool_specs)
            except LlmError as exc:
                log.warning("agent.llm_error kind=%s detail=%s", exc.kind, exc.message)
                reply = _LLM_ERROR_REPLIES.get(exc.kind, _GENERIC_LLM_REPLY)
                return AgentOutcome(reply, tuple(messages), tuple(tools_used), "llm_error",
                                    tools_ok=tuple(tools_ok), auth_failed=bool(auth_failed))

            if not turn.tool_calls:
                answer = turn.text.strip()
                if not answer:
                    answer = "I couldn't put an answer together. Please try rephrasing."
                messages.append(Message(role="assistant", text=answer, raw=turn.raw))
                unverified = unverified_figures(
                    answer, evidence_text(system, messages[:-1]))
                if unverified:  # a count only: the figures themselves are student data
                    log.warning("agent.unverified_figures count=%d", len(unverified))
                return AgentOutcome(answer, tuple(messages), tuple(tools_used),
                                    "answered" if turn.text.strip() else "empty",
                                    pending[-1] if pending else None, unverified,
                                    tuple(tools_ok), bool(auth_failed))

            calls = turn.tool_calls[: self._max_calls]
            messages.append(Message(role="assistant", text=turn.text, tool_calls=calls,
                                    raw=turn.raw))
            outcomes = tuple(self._run(ctx, call, tools_used, tools_ok, pending, auth_failed) for call in calls)
            messages.append(Message(role="tool", outcomes=outcomes))

        log.warning("agent.step_limit steps=%d", self._max_steps)
        reply = "I wasn't able to finish that in a reasonable number of steps. Please try a simpler question."
        return AgentOutcome(reply, tuple(messages), tuple(tools_used), "step_limit",
                            tools_ok=tuple(tools_ok), auth_failed=bool(auth_failed))

    @staticmethod
    def _timed_out(messages: list[Message], tools_used: list[str], tools_ok: list[str],
                   auth_failed: list[bool]) -> AgentOutcome:
        log.warning("agent.timeout steps_done=%d", len(tools_used))
        return AgentOutcome("That took too long, so I stopped. Please try again, or ask a "
                            "simpler question.", tuple(messages), tuple(tools_used), "timeout",
                            tools_ok=tuple(tools_ok), auth_failed=bool(auth_failed))

    def _run(self, ctx: ToolContext, call: ToolCall, tools_used: list[str],
             tools_ok: list[str], pending: list[PendingAction],
             auth_failed: list[bool]) -> ToolOutcome:
        started = time.monotonic()
        result = self._registry.run(call.name, ctx, call.args)
        # Audit line: which tool, whether it worked, how long. Never arguments or data.
        known = call.name in self._registry.names()   # model-made names are never logged
        log.info("agent.tool name=%s ok=%s error=%s ms=%d", call.name if known else "unknown",
                 result.ok,
                 result.error, int((time.monotonic() - started) * 1000))
        tools_used.append(call.name)
        if result.error == "session_expired":
            auth_failed.append(True)
        if result.ok:
            tools_ok.append(call.name)
        if result.pending is not None:
            pending.append(result.pending)
        return ToolOutcome(call=call, payload=wrap_for_model(result.to_payload()))
