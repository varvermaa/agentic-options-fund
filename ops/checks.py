#!/usr/bin/env python3
"""The risk manager's daily checks and the execution trader's fill numbers, as code.

  python3 ops/checks.py          # PASS or FAIL lines (also run by the ping before the daily screen; a FAIL blocks new entries)
  python3 ops/checks.py fills    # fill rate and price against the limit, from Alpaca's own order list
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
from antpaper import alpaca, events, vrp  # noqa: E402

FUND_MAX_LOSS, RESERVE = 15000, 25000     # docs/fund/sleeves.md
SECRET = re.compile(r"(?i)secret[\w\"' -]*[:=]\s*[\"']?[A-Za-z0-9/+]{38,}")


def run(positions, risk_rows, equity, cfg, today):
    """Returns [(ok, text)] for every check. Reads only."""
    out = []
    try:
        alpaca._request("GET", "https://api.alpaca.markets/v2/account", None, None, None, 5, 0, [0])   # refused before any network use; not logged
        out.append((False, "paper only: a live host was accepted"))
    except Exception as e:
        out.append(("refus" in str(e).lower() or "only" in str(e).lower(), f"paper only: live host blocked ({str(e)[:60]})"))
    spreads, alarms = vrp.spreads_from_positions(positions, cfg)
    out.append((not alarms, "defined risk: " + ("; ".join(alarms) or f"{len(spreads)} spread(s), every short leg covered")))
    risk = sum(r["max_loss"] for r in risk_rows)
    out.append((risk <= min(FUND_MAX_LOSS, cfg["max_heat_frac"] * equity), f"open max loss ${risk:,.0f}"))
    late = [s["ticker"] for s in spreads if (dt.date.fromisoformat(s["expiry"]) - today).days <= cfg["exit_dte"]]
    out.append((not late, "no spread left open at 7 days to expiry" if not late else f"still open at 7 days or less to expiry: {late}"))
    cal = events.load()
    found = [(s["ticker"], events.check(s["ticker"], s["expiry"], today, cal)) for s in spreads]
    hit = [f"{t} {v}" for t, (veto, _) in found for v in veto]
    unknown = [u for _, (_, unk) in found for u in unk]     # reported, not a FAIL: a trade already open cannot be vetoed
    out.append((not hit, "; ".join(hit) if hit else "no known company event inside an open trade" + (f" (unknown: {'; '.join(unknown)})" if unknown else "")))
    for p in ("state/state.json", "state/SPY/state.json"):
        try:
            b = json.load(open(os.path.join(HERE, p))).get("broker_check") or {}
        except (OSError, ValueError):
            b = {}
        out.append((bool(b.get("ok")), f"{p} matches the broker" if b.get("ok") else f"{p} does not match the broker: {str(b)[:120]}"))
    sgov = sum(float(p["market_value"]) for p in positions if p["symbol"] == "SGOV")
    out.append((abs(sgov - RESERVE) <= 0.05 * RESERVE, f"reserve ${sgov:,.0f} in SGOV"))
    out.append(secrets())
    return out


def secrets():
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=HERE, capture_output=True, text=True).stdout.split("\n")
    bad = [f for f in files if f and os.path.isfile(os.path.join(HERE, f)) and SECRET.search(open(os.path.join(HERE, f), errors="ignore").read())]
    return not bad, "no secret key in any file that can be committed" if not bad else f"possible secret in {bad}"


def fills():
    rows = alpaca.request("GET", alpaca.TRADE + "/v2/orders", {"status": "all", "limit": 500, "nested": "true"})
    done = [o for o in rows if o["status"] in ("filled", "expired", "canceled", "rejected")]
    got = [o for o in done if o["status"] == "filled"]
    better = [float(o["limit_price"]) - float(o["filled_avg_price"]) for o in got if o.get("limit_price") and o.get("filled_avg_price")]
    return {"finished_orders": len(done), "filled": len(got), "fill_rate": round(len(got) / len(done), 3) if done else None,
            "avg_better_than_limit_per_share": round(sum(better) / len(better), 3) if better else None}


if __name__ == "__main__":
    if sys.argv[1:] == ["fills"]:
        print(json.dumps(fills()))
    else:
        import run_desk
        c, pos = run_desk.cfg_load(), alpaca.positions()
        res = run(pos, run_desk.open_risk_rows(run_desk.managed_book(pos, c)[0], c), float(alpaca.account()["equity"]), c, dt.datetime.now(run_desk.ET).date())
        for ok, t in res:
            print("PASS" if ok else "FAIL", t)
        sys.exit(any(not ok for ok, _ in res))
