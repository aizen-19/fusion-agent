"""Build the model client from settings (shared by the terminal chat and the web app)."""
from __future__ import annotations

from fusion_agent.config import LlmSettings
from fusion_agent.llm.fallback import FallbackLlm
from fusion_agent.llm.gemini import GeminiClient


def build_llm(settings: LlmSettings) -> FallbackLlm:
    """Primary model first. Models that have a fallback behind them don't retry
    themselves, so a slow model costs one wait, not two."""
    last = len(settings.models) - 1
    return FallbackLlm([
        (name, GeminiClient(settings.gemini_api_key, name,
                            timeout=settings.llm_timeout_seconds,
                            max_retries=1 if i == last else 0))
        for i, name in enumerate(settings.models)])
