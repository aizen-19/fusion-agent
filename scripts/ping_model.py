"""Send tiny requests to Gemini and show status, timing and Google's error text.
Usage: python scripts/ping_model.py [model]   (never prints the key)"""
from __future__ import annotations

import os
import sys
import time

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from fusion_agent.config import load_env_file

load_env_file(".env")
key = os.environ.get("GEMINI_API_KEY", "")
model = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
if not key:
    sys.exit("GEMINI_API_KEY is not set in .env")
url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
base = {"contents": [{"role": "user", "parts": [{"text": "Say hello in five words."}]}]}
tool = {"tools": [{"functionDeclarations": [
    {"name": "get_time", "description": "Returns the time."}]}]}

for label, body in (("plain", base), ("with tool", {**base, **tool})):
    start = time.monotonic()
    try:
        r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=60)
    except requests.RequestException as exc:
        print(f"{label}: {type(exc).__name__} after {time.monotonic() - start:.1f}s")
        continue
    took = time.monotonic() - start
    if r.status_code == 200:
        print(f"{label}: HTTP 200 in {took:.1f}s")
    else:
        try:
            msg = r.json().get("error", {}).get("message", "")[:300]
        except ValueError:
            msg = r.text[:300]
        print(f"{label}: HTTP {r.status_code} in {took:.1f}s -> {msg}")
