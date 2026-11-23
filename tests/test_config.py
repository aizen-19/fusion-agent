import pytest

from fusion_agent.config import ConfigError, Settings


def env(**kw: str) -> dict[str, str]:
    return {k: v for k, v in kw.items()}


def test_requires_base_url() -> None:
    with pytest.raises(ConfigError, match="ERP_BASE_URL is required"):
        Settings.from_env({})


def test_accepts_https_origin_and_strips_trailing_slash() -> None:
    s = Settings.from_env(env(ERP_BASE_URL="https://fusion.example.ac.in/"))
    assert s.erp_base_url == "https://fusion.example.ac.in"
    assert s.erp_timeout_seconds == 10.0 and s.erp_max_retries == 2


def test_rejects_plain_http_unless_explicitly_allowed() -> None:
    with pytest.raises(ConfigError, match="https"):
        Settings.from_env(env(ERP_BASE_URL="http://127.0.0.1:8001"))
    ok = Settings.from_env(env(ERP_BASE_URL="http://127.0.0.1:8001",
                               ERP_ALLOW_INSECURE_HTTP="1"))
    assert ok.allow_insecure_http


@pytest.mark.parametrize("url", [
    "https://user:pw@fusion.example.ac.in",
    "https://fusion.example.ac.in/api",
    "https://fusion.example.ac.in?x=1",
    "ftp://fusion.example.ac.in",
    "https://",
])
def test_rejects_bad_origins(url: str) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env(env(ERP_BASE_URL=url))


@pytest.mark.parametrize("name,value", [
    ("ERP_TIMEOUT_SECONDS", "0"),
    ("ERP_TIMEOUT_SECONDS", "abc"),
    ("ERP_MAX_RETRIES", "9"),
    ("ERP_MAX_RESPONSE_BYTES", "5"),
])
def test_rejects_out_of_range_numbers(name: str, value: str) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"ERP_BASE_URL": "https://fusion.example.ac.in", name: value})
