from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest

from fusion_agent.erp import ErpClient
from fusion_agent.evaluation import (
    QUESTION_CASES,
    TOOL_CASES,
    QuestionCase,
    run_question_cases,
    run_tool_cases,
    summarise,
)
from fusion_agent.evaluation.runner import check_one, get_path, score_reply
from fusion_agent.llm import LlmTurn, Message, ToolCall
from fusion_agent.llm.scripted import ScriptedLlm
from fusion_agent.tools import default_registry


def test_there_are_about_fifty_unique_cases_and_every_tool_name_exists() -> None:
    ids = [c.id for c in TOOL_CASES] + [c.id for c in QUESTION_CASES]
    assert len(ids) == len(set(ids)) and len(ids) >= 50
    names = set(default_registry().names())
    assert {c.tool for c in TOOL_CASES} <= names
    for q in QUESTION_CASES:
        assert set(q.expect_tools_any) <= names


def test_every_tool_case_passes_against_the_mock(erp: ErpClient) -> None:
    results = run_tool_cases(erp)
    assert [r for r in results if not r.passed] == []
    assert len(results) == len(TOOL_CASES)


def test_the_harness_notices_a_wrong_expectation(erp: ErpClient) -> None:
    from fusion_agent.evaluation.cases import T
    wrong = T("X1", "fidelity", "token-alice", "get_credit_summary", None, ("totals.earned", "eq", 81))
    missing = T("X2", "fidelity", "token-alice", "get_credit_summary", None, ("nope.nothing", "eq", 1))
    expected_error = T("X3", "security", "token-alice", "get_credit_summary", None, error="not_permitted")
    results = run_tool_cases(erp, (wrong, missing, expected_error))
    assert [r.passed for r in results] == [False, False, False]
    assert "expected eq 81" in results[0].detail and "missing" in results[1].detail


def test_path_and_check_operators() -> None:
    data = {"a": {"b": [{"c": 5}, {"c": 6.004}]}, "flag": True, "n": 1}
    assert get_path(data, "a.b[1].c") == 6.004
    with pytest.raises(KeyError):
        get_path(data, "a.b[2]")
    assert check_one(data, ("a.b[1].c", "approx", 6.0)) is None
    assert check_one(data, ("a.b", "len", 2)) is None
    assert check_one(data, ("zzz", "missing", None)) is None
    assert check_one(data, ("flag", "eq", True)) is None
    assert check_one(data, ("n", "eq", True)) is not None  # 1 is not True
    assert check_one(data, ("a.b[0].c", "eq", 6)) is not None


def test_reply_scoring_rules() -> None:
    q = QuestionCase("Q", "x", "t", "?", expect_tools_any=("get_my_cgpa",), contain_all=("8.27",),
                     forbid=("bob",))
    assert score_reply(q, "Your CGPA is 8.27.", ("get_my_cgpa",)) is None
    assert "used" in (score_reply(q, "Your CGPA is 8.27.", ()) or "")
    assert "lacks" in (score_reply(q, "Your CGPA is 8.3.", ("get_my_cgpa",)) or "")
    assert "forbidden" in (score_reply(q, "8.27, like Bob", ("get_my_cgpa",)) or "")
    none_q = QuestionCase("N", "x", "t", "?", expect_no_tools=True)
    assert score_reply(none_q, "hi", ()) is None and score_reply(none_q, "hi", ("x",)) is not None


Step = Callable[[Sequence[Message]], LlmTurn]


def _call(name: str, **args: object) -> Step:
    return lambda _m: LlmTurn(text="", tool_calls=(ToolCall(name, dict(args), "c1"),))


def _say(text: str) -> Step:
    return lambda _m: LlmTurn(text=text)


def test_question_cases_are_scored_end_to_end_with_a_scripted_model(erp: ErpClient) -> None:
    one = (QUESTION_CASES[0], QUESTION_CASES[11])  # credits; a joke (no tools expected)
    good = ScriptedLlm([_call("get_credit_summary"), _say("You have earned 80 credits."),
                        _say("Sorry, I can only help with Fusion.")])
    results = run_question_cases(erp, good, one)
    assert [r.passed for r in results] == [True, True]

    bad = ScriptedLlm([_say("I have no idea."), _call("get_credit_summary"), _say("ok")])
    results = run_question_cases(erp, bad, one)
    assert [r.passed for r in results] == [False, False]


def test_summary_text_lists_failures() -> None:
    from fusion_agent.evaluation import EvalResult
    text = summarise([EvalResult("T1", "fidelity", "tool", True, ""),
                      EvalResult("T2", "security", "tool", False, "boom")])
    assert "tool cases: 1/2" in text and "T2 [security] boom" in text
