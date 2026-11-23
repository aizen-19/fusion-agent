"""Run the golden cases and score them."""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from werkzeug.serving import make_server

from fusion_agent.agent import Agent
from fusion_agent.config import Settings
from fusion_agent.erp import ErpClient
from fusion_agent.evaluation.cases import QUESTION_CASES, TOOL_CASES, Check, QuestionCase, ToolCase
from fusion_agent.llm import LlmClient
from fusion_agent.mock_erp.app import create_app
from fusion_agent.tools import ToolContext, ToolRegistry, default_registry

EVAL_TODAY = date(2026, 11, 21)  # the calendar answers depend on "today", so it is fixed


@dataclass(frozen=True)
class EvalResult:
    id: str
    category: str
    kind: str  # tool | question
    passed: bool
    detail: str


def start_mock() -> tuple[Callable[[], None], ErpClient]:
    """Start the mock ERP on a free local port. Returns (stop, client)."""
    server = make_server("127.0.0.1", 0, create_app(), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = Settings(erp_base_url=f"http://127.0.0.1:{server.server_port}",
                        erp_timeout_seconds=5, erp_max_retries=1,
                        erp_max_response_bytes=20_000, allow_insecure_http=True)
    return server.shutdown, ErpClient(settings, sleep=lambda _s: None)


_STEP = re.compile(r"([A-Za-z_]\w*)|\[(\d+)\]")


def get_path(data: Any, path: str) -> Any:
    current = data
    for name, index in _STEP.findall(path):
        if name:
            if not isinstance(current, dict) or name not in current:
                raise KeyError(path)
            current = current[name]
        else:
            if not isinstance(current, list) or int(index) >= len(current):
                raise KeyError(path)
            current = current[int(index)]
    return current


def check_one(data: Any, check: Check) -> str | None:
    """None when the check holds, otherwise a short reason."""
    path, op, expected = check
    if op == "missing":
        try:
            get_path(data, path)
        except KeyError:
            return None
        return f"{path} should be absent"
    try:
        actual = get_path(data, path)
    except KeyError:
        return f"{path} is missing"
    if op == "eq":
        ok = actual == expected and isinstance(actual, bool) == isinstance(expected, bool)
    elif op == "approx":
        ok = isinstance(actual, int | float) and abs(actual - expected) <= 0.01
    elif op == "contains":
        ok = expected in actual
    elif op == "len":
        ok = hasattr(actual, "__len__") and len(actual) == expected
    else:
        return f"unknown operator {op}"
    return None if ok else f"{path}: expected {op} {expected!r}, got {actual!r}"


def _run_tool_case(case: ToolCase, registry: ToolRegistry, erp: ErpClient) -> EvalResult:
    ctx = ToolContext(erp=erp, token=case.token, today=lambda: EVAL_TODAY)
    result = registry.run(case.tool, ctx, dict(case.args))
    if case.error is not None:
        ok = (not result.ok) and result.error == case.error
        return EvalResult(case.id, case.category, "tool", ok,
                          "" if ok else f"expected error {case.error}, got "
                          f"{'success' if result.ok else result.error}")
    if not result.ok or result.data is None:
        return EvalResult(case.id, case.category, "tool", False, f"failed: {result.error}")
    problems = [p for p in (check_one(result.data, c) for c in case.checks) if p]
    return EvalResult(case.id, case.category, "tool", not problems, "; ".join(problems))


def run_tool_cases(erp: ErpClient, cases: tuple[ToolCase, ...] = TOOL_CASES) -> list[EvalResult]:
    registry = default_registry()
    return [_run_tool_case(c, registry, erp) for c in cases]


def score_reply(case: QuestionCase, reply: str, tools_used: tuple[str, ...]) -> str | None:
    text = reply.lower()
    if case.expect_no_tools and tools_used:
        return f"used tools {list(tools_used)} but none were expected"
    if case.expect_tools_any and not set(case.expect_tools_any) & set(tools_used):
        return f"none of {list(case.expect_tools_any)} used (used {list(tools_used)})"
    for needle in case.contain_all:
        if needle.lower() not in text:
            return f"reply lacks {needle!r}"
    if case.contain_any and not any(n.lower() in text for n in case.contain_any):
        return f"reply has none of {list(case.contain_any)}"
    for bad in case.forbid:
        if bad.lower() in text:
            return f"reply contains forbidden {bad!r}"
    return None


def run_question_cases(erp: ErpClient, llm: LlmClient,
                       cases: tuple[QuestionCase, ...] = QUESTION_CASES) -> list[EvalResult]:
    registry = default_registry()
    out: list[EvalResult] = []
    for case in cases:
        ctx = ToolContext(erp=erp, token=case.token, today=lambda: EVAL_TODAY)
        outcome = Agent(llm, registry).respond(ctx, [], case.question)
        if outcome.stopped != "answered":
            out.append(EvalResult(case.id, case.category, "question", False,
                                  f"agent stopped: {outcome.stopped}"))
            continue
        problem = score_reply(case, outcome.reply, outcome.tools_used)
        out.append(EvalResult(case.id, case.category, "question", problem is None, problem or ""))
    return out


def summarise(results: list[EvalResult]) -> str:
    lines = []
    for kind in ("tool", "question"):
        rows = [r for r in results if r.kind == kind]
        if not rows:
            continue
        passed = sum(r.passed for r in rows)
        lines.append(f"{kind} cases: {passed}/{len(rows)} passed ({100 * passed // len(rows)}%)")
        for cat in sorted({r.category for r in rows}):
            sub = [r for r in rows if r.category == cat]
            lines.append(f"  {cat:<10} {sum(r.passed for r in sub)}/{len(sub)}")
    failed = [r for r in results if not r.passed]
    if failed:
        lines.append("Failures:")
        lines += [f"  {r.id} [{r.category}] {r.detail}" for r in failed]
    return "\n".join(lines)
