"""Clean one piece of untrusted text. Kept on its own so both the agent guard and the
tools can use it without importing each other."""
from __future__ import annotations

import re

MAX_STRING = 500

_CONTROL = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")

def clean_text(value: str, limit: int = MAX_STRING) -> str:
    text = _CONTROL.sub("", value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…[truncated]"
