"""Settings, read once from the environment.

Nothing here defaults to a real server: a missing ERP_BASE_URL is an error at
start-up, not a silent fallback to production.
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """The environment does not describe a usable configuration."""


def load_env_file(path: str = ".env") -> int:
    """Load KEY=VALUE lines from a local .env into os.environ.

    Existing environment variables win, so a real deployment's settings are
    never overridden by a stray file. Returns how many values were set.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return 0
    loaded = 0
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded += 1
    return loaded


def _bounded_number(env: Mapping[str, str], name: str, default: Any,
                    low: float, high: float, cast: Callable[[str], Any] = float) -> Any:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = cast(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value


@dataclass(frozen=True)
class Settings:
    erp_base_url: str
    erp_timeout_seconds: float = 10.0
    erp_max_retries: int = 2
    erp_max_response_bytes: int = 1_000_000
    allow_insecure_http: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        base = (env.get("ERP_BASE_URL") or "").strip().rstrip("/")
        if not base:
            raise ConfigError("ERP_BASE_URL is required (e.g. https://fusion.iiitdmj.ac.in)")

        insecure = (env.get("ERP_ALLOW_INSECURE_HTTP") or "0").strip() == "1"
        parts = urlsplit(base)
        allowed = ("https", "http") if insecure else ("https",)
        if parts.scheme not in allowed:
            raise ConfigError(
                "ERP_BASE_URL must use https"
                + (" (set ERP_ALLOW_INSECURE_HTTP=1 for a local mock only)"
                   if not insecure else ""))
        if not parts.hostname:
            raise ConfigError("ERP_BASE_URL has no host")
        if parts.username or parts.password:
            raise ConfigError("ERP_BASE_URL must not contain credentials")
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ConfigError("ERP_BASE_URL must be a bare origin, with no path or query")

        return cls(
            erp_base_url=base,
            erp_timeout_seconds=_bounded_number(env, "ERP_TIMEOUT_SECONDS", 10.0, 1, 60),
            erp_max_retries=_bounded_number(env, "ERP_MAX_RETRIES", 2, 0, 5, cast=int),
            erp_max_response_bytes=_bounded_number(
                env, "ERP_MAX_RESPONSE_BYTES", 1_000_000, 10_000, 20_000_000, cast=int),
            allow_insecure_http=insecure,
        )


@dataclass(frozen=True)
class LlmSettings:
    gemini_api_key: str = field(repr=False)
    gemini_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: float = 30.0
    gemini_fallback_models: tuple[str, ...] = ()

    @property
    def models(self) -> tuple[str, ...]:
        """Primary model first, then fallbacks, without repeats."""
        return tuple(dict.fromkeys((self.gemini_model, *self.gemini_fallback_models)))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LlmSettings:
        env = os.environ if env is None else env
        key = (env.get("GEMINI_API_KEY") or "").strip()
        if not key:
            raise ConfigError("GEMINI_API_KEY is required (put it in .env, never in code)")
        model = (env.get("GEMINI_MODEL") or "gemini-3.8-flash").strip()
        return cls(
            gemini_api_key=key,
            gemini_model=model,
            llm_timeout_seconds=_bounded_number(env, "LLM_TIMEOUT_SECONDS", 30.0, 5, 120),
            gemini_fallback_models=tuple(
                m.strip() for m in (env.get("GEMINI_FALLBACK_MODELS") or "").split(",")
                if m.strip()),
        )
