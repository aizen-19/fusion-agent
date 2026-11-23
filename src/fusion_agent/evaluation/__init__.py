"""A small evaluation harness: fixed questions with known answers, scored automatically.

Two kinds of case, both run against the MOCK ERP so the right answer is known:

* tool cases check what a lookup returns (data fidelity, boundaries, errors). They need
  no AI model, are deterministic, and run in a second;
* question cases ask the whole agent in plain English and check which lookups it used and
  what its reply says. They need a real model (and a key) and are scored by a pass rate.
"""
from fusion_agent.evaluation.cases import QUESTION_CASES, TOOL_CASES, QuestionCase, ToolCase
from fusion_agent.evaluation.runner import (
    EvalResult,
    run_question_cases,
    run_tool_cases,
    start_mock,
    summarise,
)

__all__ = [
    "QUESTION_CASES",
    "TOOL_CASES",
    "EvalResult",
    "QuestionCase",
    "ToolCase",
    "run_question_cases",
    "run_tool_cases",
    "start_mock",
    "summarise",
]
