"""Chat with the agent in a terminal, against the local mock ERP (invented students).

Start the mock in one terminal:   python -m fusion_agent.mock_erp.app
Then, from the project folder:    python scripts/chat_cli.py

Needs a .env file (copy .env.example) with GEMINI_API_KEY. When asked for a token, enter
a mock one such as token-alice. The production Fusion server is refused by the settings.
"""
from __future__ import annotations

import getpass
import logging
import sys

from fusion_agent.agent import Agent
from fusion_agent.agent.verify import notice_for
from fusion_agent.config import ConfigError, LlmSettings, Settings, load_env_file
from fusion_agent.erp import ErpClient
from fusion_agent.llm import Message, build_llm
from fusion_agent.tools import ToolContext, default_registry


def main() -> int:
    load_env_file(".env")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        erp_settings = Settings.from_env()
        llm_settings = LlmSettings.from_env()
    except ConfigError as exc:
        print(f"Config problem: {exc}")
        return 2

    token = getpass.getpass("Fusion token (hidden): ").strip()
    if not token:
        print("No token entered.")
        return 2

    llm = build_llm(llm_settings)
    agent = Agent(llm, default_registry())
    ctx = ToolContext(erp=ErpClient(erp_settings), token=token)

    print("Ask about your credits, profile or notifications. Type 'exit' to quit.\n")
    history: list[Message] = []
    while True:
        try:
            question = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if question.lower() in {"exit", "quit"}:
            return 0
        if not question:
            continue
        outcome = agent.respond(ctx, history, question)
        history = list(outcome.messages)
        used = f"  [tools: {', '.join(outcome.tools_used)}]" if outcome.tools_used else ""
        print(f"fusion> {outcome.reply}{used}")
        notice = notice_for(outcome.tools_ok, outcome.unverified)
        print(f"        {notice}\n" if notice else "")


if __name__ == "__main__":
    sys.exit(main())
