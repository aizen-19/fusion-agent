"""Security-review finding 6: the shipped build must contain no way to change anything in Fusion.

The course-drop demo lives in examples/ (not packaged, not copied into the Docker image).
These tests fail if write code, or a switch for it, creeps back into src/.
"""
from __future__ import annotations

import re
from pathlib import Path

from fusion_agent.erp import ErpClient
from fusion_agent.tools import default_registry, read_only_tools
from fusion_agent.web import create_app

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "fusion_agent"
HEADERS = {"Authorization": "Token token-alice"}


def _python_files() -> list[Path]:
    return [p for p in SRC.rglob("*.py")]


def test_every_shipped_tool_only_reads() -> None:
    assert all(tool.read_only for tool in read_only_tools())
    registry = default_registry()
    assert not registry.has_actions
    assert not [n for n in registry.names() if n.startswith(("propose_", "submit_"))]


def test_no_write_switch_or_write_endpoint_in_the_shipped_source() -> None:
    forbidden = ("ENABLE_WRITE_TOOLS", "propose_course_drop", "submit_course_drop",
                 "drop-course", "registrations_drop", "ACTIONS_PROMPT")
    for path in _python_files():
        if "mock_erp" in path.parts:      # the fake ERP may implement the demo's endpoints
            continue
        text = path.read_text(encoding="utf-8")
        for word in forbidden:
            assert word not in text, f"{word} found in {path.relative_to(ROOT)}"


def test_read_only_false_appears_only_where_the_machinery_is_defined() -> None:
    allowed = {SRC / "tools" / "base.py", SRC / "tools" / "registry.py"}
    for path in _python_files():
        if re.search(r"read_only\s*=\s*False", path.read_text(encoding="utf-8")):
            assert path in allowed, f"read_only=False in {path.relative_to(ROOT)}"


def test_the_confirm_endpoint_has_nothing_to_run_without_actions(erp: ErpClient) -> None:
    from fusion_agent.agent import Agent
    from fusion_agent.llm.scripted import ScriptedLlm

    registry = default_registry()
    app = create_app(erp=erp, agent=Agent(ScriptedLlm([]), registry), registry=registry)
    client = app.test_client()
    assert client.get("/healthz").get_json()["actions"] is False
    r = client.post("/api/confirm", json={"session_id": "s", "action_id": "a"}, headers=HEADERS)
    # Nothing can ever be pending, so a confirm finds nothing to run.
    assert r.status_code == 404 and r.get_json()["error"] == "no_such_action"


def test_the_docker_image_does_not_contain_the_examples() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "examples" not in dockerfile
    assert "COPY src ./src" in dockerfile
