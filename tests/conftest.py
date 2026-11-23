from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from werkzeug.serving import make_server

from fusion_agent.config import Settings
from fusion_agent.erp import ErpClient
from fusion_agent.mock_erp.app import create_app
from fusion_agent.tools import ToolContext


@pytest.fixture(scope="session")
def mock_base_url() -> Iterator[str]:
    server = make_server("127.0.0.1", 0, create_app(), threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def settings(mock_base_url: str) -> Settings:
    return Settings(erp_base_url=mock_base_url, erp_timeout_seconds=5, erp_max_retries=2,
                    erp_max_response_bytes=20_000, allow_insecure_http=True)


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def erp(settings: Settings, sleeps: list[float]) -> ErpClient:
    return ErpClient(settings, sleep=sleeps.append)


@pytest.fixture
def ctx_for(erp: ErpClient):
    def make(token: str) -> ToolContext:
        return ToolContext(erp=erp, token=token)
    return make
