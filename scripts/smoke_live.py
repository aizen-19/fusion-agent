"""Read-only check of every agent tool against the REAL Fusion ERP.

Run this on your own machine (on the campus network), as yourself:

    set ERP_BASE_URL=https://fusion.iiitdmj.ac.in      (Windows: use `set`;  Linux/macOS: `export`)
    python scripts/smoke_live.py

It asks for your Fusion token with a hidden prompt, so the token never appears in your
shell history or on screen. It runs each READ-ONLY tool once (one GET per tool, plus the
result-checking POSTs the CGPA tools use, which only read) and prints a short summary of
each, to compare with what you see in Fusion. Nothing is changed in Fusion. The token is
not written anywhere. Write actions are not part of the default tool list and are not run.

Get the token from the browser: DevTools -> Application -> Local Storage ->
fusion.iiitdmj.ac.in -> `authToken`. Treat it like a password and never paste
it into a chat or a commit.
"""
from __future__ import annotations

import getpass
import sys
from typing import Any

from fusion_agent.config import ConfigError, Settings
from fusion_agent.erp import ErpClient
from fusion_agent.tools import ToolContext, default_registry

# Tools that need an argument get a harmless sample one (numbers only, never an identity).
SAMPLE_ARGS: dict[str, dict[str, Any]] = {"plan_cgpa_target": {"target_cgpa": 8.0}}


def _summary(name: str, data: dict[str, Any]) -> str:
    """A few lines per tool: enough to compare with Fusion, no raw dumps."""
    if name == "plan_cgpa_target":
        return (f"to reach 8.0 you need an average SPI of {data.get('needed_average_spi')} "
                f"over {data.get('credits_ahead')} credits ({data.get('verdict')}); "
                f"current CGPA {data.get('current_cgpa')}")
    if name == "get_graduation_outlook":
        return (f"remaining={data.get('degree_credits', {}).get('remaining')} "
                f"avg per semester={data.get('average_credits_per_remaining_semester')} "
                f"semesters left={data.get('semesters_after_current')}")
    if name == "get_upcoming_deadlines":
        return f"{len(data.get('events', []))} entries in the next {data.get('window_days')} days"
    if name == "get_my_swayam_requests":
        return f"{data.get('count')} request(s): {[r['status'] for r in data.get('requests', [])]}"
    if name == "get_my_registration_semesters":
        return f"semesters {[s['semester'] for s in data.get('semesters_with_registrations', [])]}"
    if name == "get_credit_summary":
        return f"totals={data.get('totals')} degree={data.get('degree')}"
    if name == "get_my_completed_courses":
        sems = data.get("semesters", [])
        return f"{sum(len(x.get('courses', [])) for x in sems)} courses in {len(sems)} semesters"
    if name == "get_my_cgpa":
        return f"cgpa={data.get('cgpa')}"
    if name == "get_my_spi_history":
        return f"{len(data.get('semesters', []))} semesters; latest cgpa={data.get('latest_cgpa')}"
    if name == "get_my_registered_courses":
        return (f"semester {data.get('semester_number')}: "
                f"{[c['code'] for c in data.get('courses', [])]}")
    if name == "get_my_preregistration":
        slots = data.get("slots", [])
        return (f"pre_registered={data.get('pre_registered')} {len(slots)} slots with ranked "
                f"choices, {sum(len(x['ranked_choices']) for x in slots)} courses in all")
    if name == "get_academic_calendar":
        events = data.get("events", [])
        return f"{len(events)} entries; first: {events[0] if events else None}"
    if name.endswith("_requests") and name != "get_my_swayam_requests":
        return f"{data.get('count')} request(s): {[r['status'] for r in data.get('requests', [])]}"
    if name == "get_my_account":
        return f"roll={data.get('roll_number')} active_role={data.get('active_role')}"
    return ", ".join(sorted(data))[:200]


def main() -> int:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Config problem: {exc}")
        return 2

    token = getpass.getpass("Fusion token (hidden): ").strip()
    if not token:
        print("No token entered.")
        return 2

    ctx = ToolContext(erp=ErpClient(settings), token=token)
    registry = default_registry()
    failures = 0
    for name in registry.names():
        payload = registry.run(name, ctx, SAMPLE_ARGS.get(name, {})).to_payload()
        if payload["ok"]:
            print(f"OK    {name}: {_summary(name, payload['data'])}")
        else:
            failures += 1
            print(f"ERROR {name}: {payload['error']} - {payload['message']}")
    print(f"\n{len(registry.names()) - failures} of {len(registry.names())} tools answered.")
    print("Compare each line with the same page in Fusion. A 'not_permitted' for a request "
          "tool is expected for PG/PhD students; 'you have none' is a correct answer.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
