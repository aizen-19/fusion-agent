"""Check that the figures in a reply came from the student's own Fusion data.

A model can copy a number wrongly, round it oddly or make one up. After each answer we pull the
figures and dates out of the reply and look for each one in what the tools returned during this
conversation (and in what the student typed). Figures with no match are reported to the student
as unverified. This lowers the risk; it cannot remove it: a correct number used in the wrong
sense still passes, and small whole numbers (0 to 9, such as "2 slots") are not checked because
they are usually counts the model made itself.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from fusion_agent.llm import Message

_NUMBER = re.compile(r"\d+(?:,\d{2,3})*(?:\.\d+)?")
_LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s+")
SMALL_WHOLE_NUMBERS = 10          # whole numbers below this are not checked
MAX_REPORTED = 5


def _numbers(text: str) -> list[str]:
    return _NUMBER.findall(text)


def _value(token: str) -> Decimal:
    return Decimal(token.replace(",", ""))


def _decimals(token: str) -> int:
    exponent = _value(token).as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def evidence_text(system: str, messages: Sequence[Message], extra: Iterable[str] = ()) -> str:
    """Everything a figure may legitimately come from."""
    parts = [system, *extra]
    for m in messages:
        if m.role == "user":
            parts.append(m.text)
        elif m.role == "tool":
            parts.extend(json.dumps(o.payload) for o in m.outcomes)
    return "\n".join(parts)


def unverified_figures(reply: str, evidence: str) -> tuple[str, ...]:
    """Figures in `reply` that appear nowhere in `evidence` (exactly, or by rounding)."""
    known = {_value(t) for t in _numbers(evidence)}
    unmatched: list[str] = []
    for token in _numbers(_LIST_MARKER.sub("", reply)):
        value = _value(token)
        places = _decimals(token)
        if places == 0 and value < SMALL_WHOLE_NUMBERS:
            continue
        if value in known:
            continue
        if places and any(_rounds_to(k, value, places) for k in known):
            continue
        if token not in unmatched:
            unmatched.append(token)
    return tuple(unmatched[:MAX_REPORTED])


def _rounds_to(known: Decimal, shown: Decimal, places: int) -> bool:
    """True if `shown` is `known` rounded or cut to `places` decimals."""
    step = Decimal(1).scaleb(-places)
    return shown in (known.quantize(step, rounding=ROUND_HALF_UP),
                     known.quantize(step, rounding=ROUND_DOWN))


def notice_for(tools_used: Sequence[str], unverified: Sequence[str]) -> str:
    """Plain text shown under a reply. Empty when there is nothing to say."""
    lines = []
    if tools_used:
        lines.append("From your Fusion record. Check Fusion for official results.")
    if unverified:
        lines.append("I could not match these figures to your Fusion record: "
                     + ", ".join(unverified) + ". Please check them in Fusion.")
    return " ".join(lines)
