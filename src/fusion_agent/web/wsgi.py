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
from fusion_agent.config import LlmSettings, Settings, load_env_file
from fusion_agent.erp import ErpClient
from fusion_agent.llm import build_llm
from fusion_agent.tools import default_registry
from fusion_agent.web.app import create_app


def create() -> Flask:
    load_env_file(".env")
    level = getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(level=level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    registry = default_registry()   # read-only: the shipped build has no write tool
    agent = Agent(build_llm(LlmSettings.from_env()), registry, system_prompt=SYSTEM_PROMPT)
    return create_app(erp=ErpClient(settings), agent=agent, registry=registry)
