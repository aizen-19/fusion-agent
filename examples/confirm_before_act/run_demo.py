"""Run the confirm-before-act course-drop demo against the local mock ERP.

    python examples/confirm_before_act/run_demo.py

Starts the invented ERP inside this process (nothing can reach the real Fusion), then the chat
page on http://127.0.0.1:8000. Sign in with token-alice and ask: "I want to drop CS302".
The assistant only prepares the request; the Confirm button under its reply sends it, and only
to the mock. The shipped app has no such tool.
"""
from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from werkzeug.serving import make_server

# Allow running as a plain script from the project folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.confirm_before_act.course_drop import ACTIONS_PROMPT, demo_registry
from fusion_agent.agent import Agent
from fusion_agent.agent.prompt import SYSTEM_PROMPT
from fusion_agent.config import ConfigError, LlmSettings, Settings, load_env_file
from fusion_agent.erp import ErpClient
from fusion_agent.llm import build_llm
from fusion_agent.mock_erp.app import create_app as create_mock
from fusion_agent.web.app import create_app


def main() -> int:
    load_env_file(".env")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        llm = build_llm(LlmSettings.from_env())
    except ConfigError as exc:
        print(f"Config problem: {exc}")
        return 2
    mock = make_server("127.0.0.1", 0, create_mock(), threaded=True)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    settings = Settings(erp_base_url=f"http://127.0.0.1:{mock.server_port}",
                        allow_insecure_http=True)
    registry = demo_registry()
    agent = Agent(llm, registry, system_prompt=SYSTEM_PROMPT + ACTIONS_PROMPT)
    app = create_app(erp=ErpClient(settings), agent=agent, registry=registry)
    print("DEMO MODE: invented students, a course-drop tool, nothing touches the real Fusion.")
    print("Sign in with token  token-alice  and ask: I want to drop CS302")
    print("Open http://127.0.0.1:8000")
    app.run(host="127.0.0.1", port=8000, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
