#!/usr/bin/env python3
"""Paper record of the Nasdaq trend rule in records/trend_days.csv; it sends no order.

python3 ops/trend.py   add one row per completed trading day after the last row
"""

import datetime as dt
import itertools
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from antpaper import alpaca
from ops.brain_days import TREND_FIELDS, trend_line, write_csv
from ops.brain_firm import rows

DAYS_FILE = ROOT / "records" / "trend_days.csv"
POT, FLOOR, COST = 44_000, 29_000, 0.0005
TARGET_VOLATILITY, LEVERAGE, VOLATILITY_DAYS, AVERAGE_DAYS, YEAR_DAYS = 0.25, 3, 20, 200, 252
HISTORY_DAYS = 400
CLOSING_HOUR = 16


def completed_closes(symbol: str, now: dt.datetime) -> dict[str, float]:
    """Split and dividend adjusted closes of the days whose session is over."""
    bars, _ = alpaca.daily_closes(symbol, days=HISTORY_DAYS, adjustment="all")
    today = str(now.date())
    return {b["date"]: float(b["close"]) for b in bars if b["date"] < today or (b["date"] == today and now.hour >= CLOSING_HOUR)}


def target_share(closes: Sequence[float]) -> float:
    """The part of the pot to hold in TQQQ after the last of these QQQ closes."""
    if len(closes) < AVERAGE_DAYS:
        raise ValueError(f"only {len(closes)} QQQ closes; the average needs {AVERAGE_DAYS}")
    if closes[-1] <= math.fsum(closes[-AVERAGE_DAYS:]) / AVERAGE_DAYS:
        return 0.0
    moves = [math.log(b / a) for a, b in itertools.pairwise(closes[-VOLATILITY_DAYS - 1:])]
    fund_volatility = LEVERAGE * math.sqrt(math.fsum(m * m for m in moves) / VOLATILITY_DAYS * YEAR_DAYS)
    return TARGET_VOLATILITY / max(fund_volatility, TARGET_VOLATILITY)


def new_days(saved: Sequence[Mapping[str, str]], qqq: Mapping[str, float], tqqq: Mapping[str, float]) -> list[dict[str, str]]:
    """The rows that follow the saved ones, each return taken from this fetch's price ratios."""
    if not qqq or not tqqq:
        raise ValueError("no completed QQQ or TQQQ prices")
    dates = sorted(qqq)
    last = saved[-1] if saved else None
    since = last["date"] if last else max(dates[-1], max(tqqq))
    gaps = sorted(d for d in qqq.keys() ^ tqqq.keys() if d >= since)
    if last and (since not in qqq or since not in tqqq):
        gaps = [since, *gaps]
    if gaps:
        raise ValueError(f"QQQ or TQQQ price missing for {', '.join(gaps[:5])}")
    added: list[dict[str, str]] = []
    for day in [d for d in dates if d > since] if last else dates[-1:]:
        if last and last["ended"] == "yes":
            break
        share, value, held = 0.0, float(POT), POT * (1 - COST)
        if last:
            share = float(last["share"])
            value = float(last["value"]) * (1 + share * (tqqq[day] / tqqq[last["date"]] - 1))
            held = float(last["held_value"]) * qqq[day] / qqq[last["date"]]
        target = target_share([qqq[d] for d in dates if d <= day])
        ended = value * (1 - COST * abs(target - share)) <= FLOOR
        target = 0.0 if ended else target
        value *= 1 - COST * abs(target - share)
        last = {"date": day, "share": f"{target:.6f}", "value": f"{value:.2f}", "held_value": f"{held:.2f}", "ended": "yes" if ended else "no"}
        added.append(last)
    return added


def main() -> None:
    saved = rows(DAYS_FILE)
    if not saved or saved[-1]["ended"] != "yes":
        now = dt.datetime.now(alpaca.ET)
        try:
            added = new_days(saved, completed_closes("QQQ", now), completed_closes("TQQQ", now))
        except (ValueError, OSError, alpaca.AlpacaError) as e:
            sys.exit(f"trend: nothing written: {e}")
        if added:
            saved = [*saved, *added]
            write_csv(DAYS_FILE, TREND_FIELDS, saved)
    print(f"trend {saved[-1]['date']}: {trend_line(saved[-1])}" if saved else "trend: no completed day yet")


if __name__ == "__main__":
    main()
