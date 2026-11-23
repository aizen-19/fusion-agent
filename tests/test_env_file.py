from __future__ import annotations

import os
from pathlib import Path

import pytest

from fusion_agent.config import ConfigError, LlmSettings, load_env_file


def test_loads_values_ignoring_comments_and_quotes(tmp_path: Path, monkeypatch) -> None:
    for name in ("T_A", "T_B", "T_C"):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nT_A=one\n\nT_B = "two words"\nnot a pair\nT_C=\'x\'\n')
    assert load_env_file(str(env_file)) == 3
    assert (os.environ["T_A"], os.environ["T_B"], os.environ["T_C"]) == ("one", "two words", "x")


def test_existing_environment_wins(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("T_KEEP", "from-shell")
    env_file = tmp_path / ".env"
    env_file.write_text("T_KEEP=from-file\n")
    assert load_env_file(str(env_file)) == 0 and os.environ["T_KEEP"] == "from-shell"


def test_missing_file_is_fine(tmp_path: Path) -> None:
    assert load_env_file(str(tmp_path / "nope.env")) == 0


def test_llm_settings_require_a_key_and_hide_it() -> None:
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        LlmSettings.from_env({})
    s = LlmSettings.from_env({"GEMINI_API_KEY": "secret-value", "LLM_TIMEOUT_SECONDS": "12"})
    assert "secret-value" not in repr(s) and s.llm_timeout_seconds == 12.0
    with pytest.raises(ConfigError):
        LlmSettings.from_env({"GEMINI_API_KEY": "k", "LLM_TIMEOUT_SECONDS": "1"})


def test_fallback_models_are_parsed_and_deduplicated() -> None:
    s = LlmSettings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "a",
                              "GEMINI_FALLBACK_MODELS": " b, a ,,c "})
    assert s.models == ("a", "b", "c")
    assert LlmSettings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "a"}).models == ("a",)
