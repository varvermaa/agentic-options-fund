#!/usr/bin/env python3
"""Client debrief numbers: fund equity, today's %, since start vs T-bills, and each sleeve's last action.

Deterministic: reads Alpaca's paper account (equity, last_equity) and each sleeve's saved outputs.
Prints the debrief draft in at most 3 lines; the portfolio manager may reword line 3 (next step or risk).
  python3 ops/fund_report.py           # 3-line draft
  python3 ops/fund_report.py --json    # the numbers behind it
"""
import datetime as dt
import json
import os
import sys
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

START_DATE, START_EQUITY, TBILL_RATE, FUND_RISK_LIMIT = dt.date(2026, 12, 21), 100000.0, 0.0435, 15000.0
SLEEVES = [("SPY", "state/SPY", "out/SPY"), ("ANT", "state", "out")]


def load(path: str, default: Any = None) -> Any:
    try:
        with open(os.path.join(HERE, path)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def tbill_pct(today: dt.date) -> float:
    """Simple T-bill return since the fund's start, in %."""
    return TBILL_RATE * max(0, (today - START_DATE).days) / 365 * 100


def sleeve(name: str, state_dir: str, out_dir: str, today: dt.date) -> dict[str, Any]:
    st = load(os.path.join(state_dir, "state.json"), {}) or {}
    key = ((load(os.path.join(out_dir, "key.json"), {}) or {}).get("rows") or [{}])[0]
    rules = [r["rule"] for r in ((load(os.path.join(out_dir, "decision.json"), {}) or {}).get("rows") or [])]
    rules = list(dict.fromkeys(r for r in rules if r))
    daily = (st.get("daily") or [None])[-1]
    risk = sum(float(p.get("max_loss") or 0) for p in st.get("positions") or [])
    if daily and daily.get("date") == today.isoformat():
        action = daily["action"]
    else:
        mode = (st.get("last_run") or {}).get("mode", "no run")
        action = "no run today" if not st.get("last_run") else ("preview only" if mode.startswith("preview") else mode)
    return {"sleeve": name, "action": action, "rules": rules, "scenario": f"{key.get('regime')}|{key.get('trend')}",
            "equity": daily.get("equity") if daily else st.get("cash"), "open_positions": len(st.get("positions") or []),
            "open_max_loss": round(risk, 2)}


def account_or_error_so_report_still_prints() -> dict[str, Any]:
    try:
        from antpaper import alpaca
        return alpaca.account()
    except Exception as e:
        return {"error": str(e)}


def report(today: dt.date | None = None, account: dict[str, Any] | None = None) -> dict[str, Any]:
    today = today or dt.date.today()
    if account is None:
        account = account_or_error_so_report_still_prints()
    eq = float(account.get("equity") or 0) or None
    last = float(account.get("last_equity") or 0) or None
    sl = [sleeve(n, s, o, today) for n, s, o in SLEEVES]
    reserve: list[dict[str, Any]] = []
    try:
        with open(os.path.join(HERE, "state", "reserve", "ledger.jsonl")) as f:
            reserve = [json.loads(x) for x in f if x.strip()]
    except OSError:
        pass
    risk = sum(x["open_max_loss"] for x in sl)
    return {"date": today.isoformat(), "equity": eq, "today_pct": round((eq / last - 1) * 100, 2) if eq and last else None,
            "since_start_pct": round((eq / START_EQUITY - 1) * 100, 2) if eq else None,
            "tbill_since_start_pct": round(tbill_pct(today), 2), "sleeves": sl,
            "reserve_last": reserve[-1] if reserve else None, "open_max_loss": round(risk, 2),
            "risk_limit": FUND_RISK_LIMIT, "broker_error": account.get("error")}


def lines(r: dict[str, Any]) -> list[str]:
    if r["equity"]:
        l1 = (f"Fund ${r['equity']:,.0f}: today {r['today_pct']:+.2f}%, since start {r['since_start_pct']:+.2f}% "
              f"(T-bills {r['tbill_since_start_pct']:+.2f}%).")
    else:
        l1 = f"Fund: broker unreachable ({r['broker_error']})."
    parts = [f"{s['sleeve']} {s['action']}" + (f" ({' '.join(s['rules'][:4])})" if s["rules"] else "") for s in r["sleeves"]]
    res = r["reserve_last"]
    if res:
        parts.append(f"SGOV {res.get('action', '')}".strip())
    l2 = "; ".join(parts) + "."
    l3 = f"Risk: open max loss ${r['open_max_loss']:,.0f} of ${r['risk_limit']:,.0f} limit."
    return [l1, l2, l3]


if __name__ == "__main__":
    rep = report()
    print(json.dumps(rep, indent=1) if "--json" in sys.argv else "\n".join(lines(rep)))
