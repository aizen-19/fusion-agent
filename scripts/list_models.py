"""List Gemini models your key can use for generateContent. Prints names only."""
from __future__ import annotations

import os
import sys

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from fusion_agent.config import load_env_file

load_env_file(".env")
key = os.environ.get("GEMINI_API_KEY", "")
if not key:
    sys.exit("GEMINI_API_KEY is not set in .env")
try:
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                     headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=20)
except requests.RequestException as exc:
    sys.exit(f"Could not reach Google: {type(exc).__name__}")
print("HTTP", r.status_code)
if r.status_code != 200:
    sys.exit(0)
for m in r.json().get("models", []):
    if "generateContent" in m.get("supportedGenerationMethods", []):
        print(m["name"].removeprefix("models/"))
