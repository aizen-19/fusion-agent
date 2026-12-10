"""The image has never been built here, so these only check the files agree with each other.
They do not prove the container starts."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_dockerfile_port_health_check_and_server_agree() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--bind 0.0.0.0:${WEB_PORT}" in text            # not a second, fixed port
    assert "--workers 1" in text                           # state is in memory
    assert "--worker-tmp-dir /dev/shm" in text             # root filesystem is read-only
    assert "WEB_PORT" in text.split("HEALTHCHECK", 1)[1]


def test_compose_gives_a_read_only_container_a_writable_temp_directory() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "read_only: true" in text and "- /tmp" in text and "127.0.0.1:8000:8000" in text


def test_requests_is_not_allowed_below_the_fixed_release() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'"requests>=(\d+)\.(\d+)\.(\d+)"', text)
    assert match and tuple(map(int, match.groups())) >= (2, 32, 4)   # CVE-2024-47081
