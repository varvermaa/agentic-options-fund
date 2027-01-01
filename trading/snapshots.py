"""The quality of the saved daily snapshots."""
import datetime as dt
import gzip
import json
import os
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(HERE, "state", "desk", "raw")
MIN_TWO_SIDED_QUOTE_SHARE = 0.5


def quality(name: str, day: dt.date, raw: dict[str, Any]) -> list[str]:
    """Problems in one ticker's saved snapshot."""
    snaps, bars, bad = raw.get("option_snapshots") or {}, raw.get("bars") or [], []
    quoted = sum(1 for s in snaps.values() if (s.get("latestQuote") or {}).get("bp", 0) > 0 and (s.get("latestQuote") or {}).get("ap", 0) > 0)
    if not snaps:
        bad.append(f"{name}: no option data")
    elif quoted < MIN_TWO_SIDED_QUOTE_SHARE * len(snaps):
        bad.append(f"{name}: only {quoted} of {len(snaps)} options have a two-sided quote")
    if not bars or (day - dt.date.fromisoformat(bars[-1]["date"])).days > 5:
        bad.append(f"{name}: price history is stale or empty")
    return bad


def check(day: dt.date, universe: list[str]) -> list[str]:
    bad: list[str] = []
    for name in universe:
        try:
            bad += quality(name, day, json.load(gzip.open(os.path.join(RAW, f"{day:%Y%m%d}_{name}.json.gz"), "rt")))
        except (OSError, ValueError) as e:
            bad.append(f"{name}: no saved snapshot ({type(e).__name__})")
    return bad
