"""Build the app from the environment. Run with:

    python -m fusion_agent.web                        (local)
    gunicorn "fusion_agent.web.wsgi:create()"         (server)
"""
from __future__ import annotations

import logging
import os

from flask import Flask

from fusion_agent.agent import Agent
from fusion_agent.agent.prompt import SYSTEM_PROMPT
from fusion_agent.config import ConfigError, LlmSettings, Settings, load_env_file
from fusion_agent.erp import ErpClient
from fusion_agent.llm import build_llm
from fusion_agent.tools import default_registry
from fusion_agent.tools.actions import ACTIONS_PROMPT
from fusion_agent.web.app import create_app


def create() -> Flask:
    load_env_file(".env")
    level = getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(level=level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    actions = os.environ.get("ENABLE_WRITE_TOOLS", "0") == "1"
    if actions and not settings.allow_insecure_http:
        # allow_insecure_http is only meant for the local mock, so it doubles as the
        # "this is not the real ERP" switch. Real changes need the ERP owners' sign-off.
        raise ConfigError("ENABLE_WRITE_TOOLS=1 is only allowed against the local mock ERP "
                          "(ERP_ALLOW_INSECURE_HTTP=1).")
    registry = default_registry(enable_actions=actions)
    prompt = SYSTEM_PROMPT + (ACTIONS_PROMPT if actions else "")
    agent = Agent(build_llm(LlmSettings.from_env()), registry, system_prompt=prompt)
    return create_app(erp=ErpClient(settings), agent=agent, registry=registry)
