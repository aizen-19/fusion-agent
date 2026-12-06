import pytest

from fusion_agent.config import ConfigError, Settings


def env(**kw: str) -> dict[str, str]:
    return {k: v for k, v in kw.items()}


def test_requires_base_url() -> None:
    with pytest.raises(ConfigError, match="ERP_BASE_URL is required"):
        Settings.from_env({})


def test_accepts_https_origin_and_strips_trailing_slash() -> None:
    s = Settings.from_env(env(ERP_BASE_URL="https://fusion.example.ac.in/", ERP_ALLOW_NON_LOCAL="1"))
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
        Settings.from_env(env(ERP_BASE_URL=url, ERP_ALLOW_NON_LOCAL="1"))


@pytest.mark.parametrize("name,value", [
    ("ERP_TIMEOUT_SECONDS", "0"),
    ("ERP_TIMEOUT_SECONDS", "abc"),
    ("ERP_MAX_RETRIES", "9"),
    ("ERP_MAX_RESPONSE_BYTES", "5"),
])
def test_rejects_out_of_range_numbers(name: str, value: str) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"ERP_BASE_URL": "https://fusion.example.ac.in", "ERP_ALLOW_NON_LOCAL": "1", name: value})


# ---- security review (6 Dec 2026): never point this prototype at production Fusion ----------

@pytest.mark.parametrize("url", [
    "https://fusion.iiitdmj.ac.in",
    "https://FUSION.iiitdmj.ac.in/",
    "https://fusion.iiitdmj.ac.in.",
])
@pytest.mark.parametrize("override", ["0", "1"])
def test_the_production_server_is_refused_even_with_the_override(url: str, override: str) -> None:
    with pytest.raises(ConfigError, match="production Fusion server"):
        Settings.from_env(env(ERP_BASE_URL=url, ERP_ALLOW_NON_LOCAL=override))


def test_other_machines_need_an_explicit_override() -> None:
    with pytest.raises(ConfigError, match="ERP_ALLOW_NON_LOCAL"):
        Settings.from_env(env(ERP_BASE_URL="https://sandbox.example.ac.in"))
    ok = Settings.from_env(env(ERP_BASE_URL="https://sandbox.example.ac.in",
                               ERP_ALLOW_NON_LOCAL="1"))
    assert ok.erp_base_url == "https://sandbox.example.ac.in"


@pytest.mark.parametrize("url", ["http://127.0.0.1:8001", "http://localhost:8001"])
def test_this_computer_is_allowed_without_the_override(url: str) -> None:
    ok = Settings.from_env(env(ERP_BASE_URL=url, ERP_ALLOW_INSECURE_HTTP="1"))
    assert ok.erp_base_url == url
