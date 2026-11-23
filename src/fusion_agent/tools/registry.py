"""The set of tools the model may call, looked up by name."""
from __future__ import annotations

from typing import Any

from fusion_agent.tools.account import GET_ME, GET_PROFILE_SUMMARY, GET_UNREAD_COUNT
from fusion_agent.tools.actions import PROPOSE_DROP, SUBMIT_DROP, ActionExecutor
from fusion_agent.tools.base import Tool, ToolContext, ToolResult
from fusion_agent.tools.credits import GET_COMPLETED_COURSES, GET_CREDIT_SUMMARY
from fusion_agent.tools.extra_reads import GET_REGISTRATION_SEMESTERS, GET_SWAYAM_REQUESTS
from fusion_agent.tools.planning import (
    GET_GRADUATION_OUTLOOK,
    GET_UPCOMING_DEADLINES,
    PLAN_CGPA_TARGET,
)
from fusion_agent.tools.preregistration import GET_PREREGISTRATION
from fusion_agent.tools.registration import GET_REGISTERED_COURSES
from fusion_agent.tools.requests_status import (
    GET_ACADEMIC_CALENDAR,
    GET_ADD_REQUESTS,
    GET_DROP_REQUESTS,
    GET_REPLACEMENT_REQUESTS,
)
from fusion_agent.tools.results import GET_CGPA, GET_SPI_HISTORY


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None,
                 actions: list[ActionExecutor] | None = None):
        self._actions = {a.name: a for a in actions or []}
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool name: {tool.name}")
        self._tools[tool.name] = tool

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self._tools.values()]

    def names(self) -> list[str]:
        return sorted(self._tools)

    @property
    def has_actions(self) -> bool:
        return bool(self._actions)

    def execute_action(self, name: str, ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        """Run a confirmed action. Called only by the confirm endpoint, never by the model."""
        executor = self._actions.get(name)
        if executor is None:
            return ToolResult.failure("unknown_action", "That action isn't available.")
        return Tool(name=name, description="", input_schema={"type": "object", "properties": {
            k: {} for k in args}, "required": []}, handler=executor.run, read_only=False
                    ).run(ctx, args)

    def run(self, name: str, ctx: ToolContext, args: dict[str, Any] | None) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.failure("unknown_tool", f"There is no tool called {name!r}.")
        return tool.run(ctx, args)


def default_registry(*, enable_actions: bool = False) -> ToolRegistry:
    """Read-only tools, each confirmed against the ERP source. `enable_actions` adds the
    confirm-before-act tools; only turn it on against the mock ERP."""
    tools = [GET_CREDIT_SUMMARY, GET_COMPLETED_COURSES, GET_CGPA, GET_SPI_HISTORY, GET_REGISTERED_COURSES,
             GET_ME, GET_PROFILE_SUMMARY, GET_UNREAD_COUNT, GET_ACADEMIC_CALENDAR,
             GET_DROP_REQUESTS, GET_ADD_REQUESTS, GET_REPLACEMENT_REQUESTS,
             GET_PREREGISTRATION, GET_SWAYAM_REQUESTS, GET_REGISTRATION_SEMESTERS,
             PLAN_CGPA_TARGET, GET_GRADUATION_OUTLOOK, GET_UPCOMING_DEADLINES]
    if enable_actions:
        return ToolRegistry([*tools, PROPOSE_DROP], [SUBMIT_DROP])
    return ToolRegistry(tools)
