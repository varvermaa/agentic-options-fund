#!/usr/bin/env python3
"""Tests a proposed desk-setting change against today's settings on saved market days.

  python3 ops/experiment.py register <id> <target metric> '<json change>' <hypothesis>
  python3 ops/experiment.py run <id>
  python3 ops/experiment.py list
"""
import datetime as dt
import glob
import gzip
import json
import os
import statistics as st
import sys
from typing import Any, cast

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
from antpaper import alpaca, vrp
from ops import standard

REG, RAW = os.path.join(HERE, "records", "experiments.json"), os.path.join(HERE, "state", "desk", "raw")
LOCKED = {"risk_per_trade_frac", "max_heat_frac", "max_positions_per_sector", "earned_sizing", "exit_dte", "stop_loss_mult", "take_profit_frac",
          "min_iv_rv_spread", "require_support"}
BOUNDS = {"min_dte": (30, 45), "max_dte": (30, 45), "target_dte": (30, 45), "short_delta_min": (.15, .25), "short_delta_max": (.15, .25), "short_delta_target": (.15, .25)}
MIN_TRADES = 20


def load_days() -> dict[dt.date, dict[str, tuple[Any, list[float]]]]:
    """{date: {ticker: (snapshot, closes)}} from the saved raw files."""
    days: dict[dt.date, dict[str, tuple[Any, list[float]]]] = {}
    for p in sorted(glob.glob(os.path.join(RAW, "*.json.gz"))):
        d, name = os.path.basename(p)[:-8].split("_")
        day, raw = dt.datetime.strptime(d, "%Y%m%d").date(), json.load(gzip.open(p, "rt"))
        snap, hist = alpaca.parse_snapshot(name, day, raw["option_snapshots"], raw["stock_snapshot"], raw["bars"], "saved")
        days.setdefault(day, {})[name] = (snap, [h["close"] for h in hist])
    return days


def simulate(days: dict[dt.date, dict[str, tuple[Any, list[float]]]], cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """One contract per candidate, one open trade per ticker, exits by D7 on later days. Returns (closed, still open)."""
    held: dict[str, dict[str, Any]] = {}
    closed: list[dict[str, Any]] = []
    for day in sorted(days):
        for name, (snap, closes) in days[day].items():
            if name in held:
                s = held[name]
                q = {o["symbol"]: o for o in snap["options"]}
                sig = vrp.exit_signal(s, q, day, cfg)
                a, b = cast(Any, q.get(s["short_symbol"])), cast(Any, q.get(s["long_symbol"]))
                short_mid, long_mid = vrp.mid(a), vrp.mid(b)
                if sig and short_mid is not None and long_mid is not None:
                    debit = short_mid - long_mid + cfg["slippage_frac"] * (a["ask"] - a["bid"] + b["ask"] - b["bid"])
                    closed.append({"day": str(s["day"]), "ticker": name, "rule": sig[0], "pnl": round((s["entry_credit"] - debit) * 100 - 4 * cfg["commission_per_contract"], 2)})
                    del held[name]
                continue
            if name not in {u["symbol"] for u in cfg["universe"]}:
                continue
            for c in vrp.screen(snap, closes, day, cfg, name)[1][:1]:
                held[name] = {"day": day, "expiry": c["expiration"], "short_symbol": c["short_symbol"], "long_symbol": c["long_symbol"], "entry_credit": c["credit_limit"]}
    return closed, len(held)


def verdict(base: list[dict[str, Any]], new: list[dict[str, Any]], trials: int) -> str:
    """Adopt, reject or not enough data, from two lists of closed trades."""
    a, b = [t["pnl"] for t in base], [t["pnl"] for t in new]
    if min(len(a), len(b)) < MIN_TRADES:
        return f"not enough data: {len(a)} and {len(b)} closed trades, {MIN_TRADES} needed on each side"
    mid = sorted(t["day"] for t in base + new)[(len(a) + len(b)) // 2]
    half = lambda ts, late: st.mean([t["pnl"] for t in ts if (t["day"] >= mid) == late] or [0])
    if not all(half(new, h) > half(base, h) for h in (False, True)):
        return "reject: not better in both halves of the period"
    se = (st.variance(a) / len(a) + st.variance(b) / len(b)) ** 0.5
    z, need = (st.mean(b) - st.mean(a)) / se if se else 0, st.NormalDist().inv_cdf(1 - 0.05 / max(trials, 1))
    return f"{'adopt: send to the risk manager' if z >= need else 'reject: difference could be luck'} (score {z:.2f}, bar {need:.2f} after {trials} experiment(s))"


def register(reg: list[dict[str, Any]], xid: str, metric: str, change: dict[str, Any], why: str, today: dt.date) -> list[dict[str, Any]]:
    if any(r["id"] == xid for r in reg):
        raise SystemExit(f"{xid} is already registered")
    bad = [k for k, v in change.items() if k in LOCKED or (k in BOUNDS and not BOUNDS[k][0] <= v <= BOUNDS[k][1])]
    if bad:
        raise SystemExit(f"locked by the client, cannot be tuned: {bad}")
    return reg + [{"id": xid, "registered": str(today), "metric": metric, "change": change, "hypothesis": why, "results": []}]


def main(a: list[str]) -> None:
    reg = json.load(open(REG)) if os.path.exists(REG) else []
    if a[:1] == ["register"] and len(a) >= 5:
        standard.add("experiment", register(reg, a[1], a[2], json.loads(a[3]), " ".join(a[4:]), dt.date.today())[-1])
    elif a[:1] == ["run"] and len(a) == 2:
        x = next(r for r in reg if r["id"] == a[1])
        cfg, days = json.load(open(os.path.join(HERE, "desk.json"))), load_days()
        (b, bo), (n, no) = simulate(days, cfg), simulate(days, {**cfg, **x["change"]})
        res = {"run": str(dt.date.today()), "days": len(days), "base": {"closed": len(b), "open": bo, "pnl": round(sum(t["pnl"] for t in b), 2)},
               "new": {"closed": len(n), "open": no, "pnl": round(sum(t["pnl"] for t in n), 2)}, "verdict": verdict(b, n, len(reg))}
        x["results"].append(res)
        standard.add("experiment", x, replace=True)
        print(json.dumps(res, indent=1))
    elif a == ["list"]:
        for r in reg:
            print(r["id"], "|", r["metric"], "|", r["change"], "|", (r["results"] or [{"verdict": "not run"}])[-1]["verdict"])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ValueError as problem:
        sys.exit(f"rejected: {problem}")
