"""Score the agent against the golden cases, on the MOCK ERP (invented students only).

    python scripts/run_eval.py                  # tool cases: no model, no key, ~1 second
    python scripts/run_eval.py --llm            # also ask the real model 15 questions
    python scripts/run_eval.py --llm --report eval_report.json

`--llm` needs GEMINI_API_KEY in .env (it makes about 15 to 40 model calls). Exit code 0 means
every tool case passed and, with --llm, at least --min-pass of the questions passed.
Nothing here touches the real Fusion ERP.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from fusion_agent.config import ConfigError, LlmSettings, load_env_file
from fusion_agent.evaluation import run_question_cases, run_tool_cases, start_mock, summarise
from fusion_agent.llm import build_llm


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--llm", action="store_true", help="also run the question cases")
    parser.add_argument("--min-pass", type=float, default=0.85,
                        help="minimum share of question cases that must pass (default 0.85)")
    parser.add_argument("--report", help="write a JSON report to this file")
    args = parser.parse_args()

    stop, erp = start_mock()
    try:
        results = run_tool_cases(erp)
        if args.llm:
            load_env_file(".env")
            try:
                llm = build_llm(LlmSettings.from_env())
            except ConfigError as exc:
                print(f"Config problem: {exc}")
                return 2
            results += run_question_cases(erp, llm)
    finally:
        stop()

    print(summarise(results))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump([asdict(r) for r in results], handle, indent=2)
        print(f"Report written to {args.report}")

    tools = [r for r in results if r.kind == "tool"]
    questions = [r for r in results if r.kind == "question"]
    if not all(r.passed for r in tools):
        return 1
    if questions and sum(r.passed for r in questions) / len(questions) < args.min_pass:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
