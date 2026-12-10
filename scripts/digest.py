"""Print the digest ("what needs my attention") in the terminal, against the local mock ERP.

Start the mock in one terminal:   python -m fusion_agent.mock_erp.app
Then, from the project folder:    python scripts/digest.py

No model and no API key are needed: the digest is built from fixed sentence templates. When
asked for a token, enter a mock one such as token-alice. The production Fusion server is
refused by the settings.
"""
from __future__ import annotations

import getpass
import sys

from fusion_agent.config import ConfigError, Settings, load_env_file
from fusion_agent.erp import ErpClient
from fusion_agent.tools import ToolContext
from fusion_agent.tools.digest import build_digest

TITLES = {"deadline": "Dates", "request": "Your requests", "notification": "Notifications",
          "progress": "Progress", "warning": "Worth a check"}


def main() -> int:
    load_env_file(".env")
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Config problem: {exc}")
        return 2
    token = (sys.argv[1] if len(sys.argv) > 1 else getpass.getpass("Fusion token (hidden): "))
    token = token.strip()
    if not token:
        print("No token entered.")
        return 2
    digest = build_digest(ToolContext(erp=ErpClient(settings), token=token))
    if digest.auth_failed:
        print("Your Fusion session has expired. Please sign in again.")
        return 1
    print(f"\nYour digest, {digest.today.isoformat()}")
    for kind, title in TITLES.items():
        rows = [i for i in digest.items if i.kind == kind]
        if rows:
            print(f"\n{title}")
            for item in rows:
                print(f"  - {'SOON: ' if item.urgency == 'soon' else ''}{item.text}")
    if digest.unavailable:
        print("\nCould not read: " + ", ".join(section for section, _ in digest.unavailable))
    print("\nFrom your Fusion record. Check Fusion for official information.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
