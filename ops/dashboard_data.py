#!/usr/bin/env python3
"""Builds the client dashboard's fund, sleeve and trade datasets as {rows, meta} JSON files.
  python3 ops/dashboard_data.py
"""
import datetime as dt
import glob
import json
import os
import sys
from typing import Any
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import alpaca
from antpaper.firm import COST_FUND, WEEKLY_OPERATING_COST, costs_paid, spendable

ET = ZoneInfo("America/New_York")
START_DATE, START_EQUITY, TBILL_RATE, TAX_RATE, FUND_RISK_LIMIT = dt.date(2026, 12, 21), 100000.0, 0.0435, 0.32, 15000.0
SLEEVES = [("SPY", "state/SPY/state.json", 70000.0), ("ANT", "state/state.json", 5000.0)]
OUT = os.path.join(HERE, "out", "dashboard")


def load(rel: str, default: Any = None) -> Any:
    try:
        with open(os.path.join(HERE, rel)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def tbill_pct(day: dt.date) -> float:
    return TBILL_RATE * max(0, (day - START_DATE).days) / 365 * 100


def legs_text(p: dict[str, Any]) -> str:
    return " / ".join(f"{'-' if l['side'] == 'sell' else '+'}{l['strike']:g}{l['right']}" for l in p["legs"])


def build(account: dict[str, Any], history: dict[str, Any], positions: list[dict[str, Any]], today: dt.date) -> dict[str, list[Any]]:
    books = {name: (load(path, {}) or {}) for name, path, _ in SLEEVES}
    by_day: dict[dt.date, float] = {}
    for ts, eq in zip(history.get("timestamp") or [], history.get("equity") or [], strict=False):
        d = dt.datetime.fromtimestamp(ts, ET).date()
        if eq and d >= START_DATE - dt.timedelta(days=3):
            by_day[d] = float(eq)
    eq_now = float(account.get("equity") or 0)
    if eq_now and today.weekday() < 5:
        by_day[today] = eq_now
    daily: list[dict[str, Any]] = []
    prev, peak, max_dd = START_EQUITY, START_EQUITY, 0.0
    baseline_days_before_start = [d for d in by_day if d < START_DATE]
    for d in sorted(by_day):
        if d < START_DATE and d != max(baseline_days_before_start):
            continue
        eq = by_day[d]
        peak = max(peak, eq)
        max_dd = min(max_dd, (eq / peak - 1) * 100)
        row = {"date": d.isoformat(), "equity": round(eq, 2), "day_pnl": round(eq - prev, 2),
               "day_ret_pct": round((eq / prev - 1) * 100, 3), "pnl_since_start": round(eq - START_EQUITY, 2),
               "cum_ret_pct": round((eq / START_EQUITY - 1) * 100, 3), "tbill_cum_pct": round(tbill_pct(d), 3),
               "tbill_equity": round(START_EQUITY * (1 + tbill_pct(d) / 100), 2)}
        for name, _, _ in SLEEVES:
            r = next((x for x in books[name].get("daily") or [] if x["date"] == d.isoformat()), None)
            row[f"{name.lower()}_equity"] = r["equity"] if r else None
        daily.append(row)
        prev = eq

    trades: list[dict[str, Any]] = []
    closed_all: list[dict[str, Any]] = []
    for name, _, _ in SLEEVES:
        b = books[name]
        for p in b.get("closed") or []:
            closed_all.append(p)
            trades.append({"sleeve": name, "id": f"{name}-{p['id']}", "status": "closed", "opened": p["opened"],
                           "closed": p["closed"], "expiry": p["expiry"], "structure": p["structure"].replace("_", " "),
                           "legs": legs_text(p), "contracts": p["contracts"], "entry_per_share": p["entry_per_share"],
                           "max_loss": p["max_loss"], "pnl": p["pnl"],
                           "return_on_risk_pct": round(p["pnl"] / p["max_loss"] * 100, 1) if p.get("max_loss") else None,
                           "fees": round((p.get("commission_open") or 0) + (p.get("commission_close") or 0), 2),
                           "close_reason": (p.get("close_reason") or ["", ""])[0], "scenario": p.get("scenario"),
                           "levers": p.get("arm"), "fills": p.get("fill_source")})
        for p in b.get("positions") or []:
            trades.append({"sleeve": name, "id": f"{name}-{p['id']}", "status": "open", "opened": p["opened"],
                           "closed": None, "expiry": p["expiry"], "structure": p["structure"].replace("_", " "),
                           "legs": legs_text(p), "contracts": p["contracts"], "entry_per_share": p["entry_per_share"],
                           "max_loss": p["max_loss"], "pnl": None, "return_on_risk_pct": None,
                           "fees": p.get("commission_open"), "close_reason": None, "scenario": p.get("scenario"),
                           "levers": p.get("arm"), "fills": p.get("fill_source")})
    trades.sort(key=lambda t: (t["opened"], t["id"]), reverse=True)

    pos = {p["symbol"]: p for p in positions}
    sleeves: list[dict[str, Any]] = []
    for name, _, cap in SLEEVES:
        b = books[name]
        last = (b.get("daily") or [None])[-1]
        eq = last["equity"] if last else b.get("cash", cap)
        cl = b.get("closed") or []
        sleeves.append({"sleeve": name, "what": "Weekly SPY option spreads" if name == "SPY" else "Weekly ANT option spreads",
                        "capital": cap, "value": round(eq, 2), "pnl": round(eq - cap, 2),
                        "return_pct": round((eq / cap - 1) * 100, 2), "open_positions": len(b.get("positions") or []),
                        "at_risk": round(sum(p["max_loss"] for p in b.get("positions") or []), 2),
                        "trades_closed": len(cl), "win_rate_pct": round(sum(c["won"] for c in cl) / len(cl) * 100, 1) if cl else None,
                        "last_action": last["action"] if last else "not started"})
    sg = pos.get(COST_FUND)
    sg_val = costs_paid(positions)
    capital_left = spendable(eq_now, positions)
    res_rows = [json.loads(x) for x in open(os.path.join(HERE, "state/reserve/ledger.jsonl"))] \
        if os.path.exists(os.path.join(HERE, "state/reserve/ledger.jsonl")) else []
    sleeves.append({"sleeve": "Operating costs", "what": "SGOV (0-3 month T-bill ETF): money spent, never sold", "capital": round(sg_val, 2),
                    "value": round(sg_val, 2), "pnl": round(float(sg["unrealized_pl"]), 2) if sg else 0.0,
                    "return_pct": round(float(sg["unrealized_plpc"]) * 100, 2) if sg else 0.0,
                    "open_positions": 1 if sg else 0, "at_risk": None, "trades_closed": None, "win_rate_pct": None,
                    "last_action": (res_rows[-1].get("action") if res_rows else "not started") + ("" if sg else " (order pending)")})

    first = daily[0] if daily else None
    last = daily[-1] if daily else None
    gain = (eq_now - START_EQUITY) if eq_now else 0.0
    at_risk = sum(s["at_risk"] or 0 for s in sleeves)
    wins = sum(c["won"] for c in closed_all)
    summary = [{
        "asof": dt.datetime.now(ET).strftime("%Y-%m-%d %H:%M ET"), "start_date": START_DATE.isoformat(),
        "start_equity": START_EQUITY, "equity": round(eq_now, 2), "pnl_since_start": round(gain, 2),
        "since_start_pct": round(gain / START_EQUITY * 100, 3),
        "today_pnl": round(eq_now - float(account.get("last_equity") or eq_now), 2),
        "today_pct": round((eq_now / float(account.get("last_equity") or eq_now) - 1) * 100, 3) if eq_now else 0.0,
        "tbill_since_start_pct": round(tbill_pct(today), 3),
        "vs_tbill_pct": round(gain / START_EQUITY * 100 - tbill_pct(today), 3),
        "after_tax_pnl": round(gain * (1 - TAX_RATE) if gain > 0 else gain, 2),
        "at_risk_options": round(at_risk, 2), "risk_limit": FUND_RISK_LIMIT, "reserve_value": round(sg_val, 2),
        "spendable": round(capital_left, 2), "weeks_left": max(0, int(capital_left // WEEKLY_OPERATING_COST)),
        "cash": round(float(account.get("cash") or 0), 2), "trades_closed": len(closed_all),
        "open_trades": sum(1 for t in trades if t["status"] == "open"),
        "win_rate_pct": round(wins / len(closed_all) * 100, 1) if closed_all else None,
        "realized_pnl": round(sum(c["pnl"] for c in closed_all), 2),
        "fees_modeled": round(sum(t["fees"] or 0 for t in trades), 2),
        "max_drawdown_pct": round(max_dd, 3), "trading_days": sum(1 for r in daily if r["date"] >= START_DATE.isoformat()),
        "first_day": first["date"] if first else None, "last_day": last["date"] if last else None}]
    return {"fund_daily": daily, "fund_summary": summary, "sleeves": sleeves, "trades": trades}


def test_rows() -> list[dict[str, Any]]:
    """Client-requested TEST orders (ops/test_trade.py), kept apart from the sleeves."""
    sys.path.insert(0, os.path.join(HERE, "ops"))
    from ops import test_trade
    rows: list[dict[str, Any]] = []
    for r in test_trade.status():
        legs = " / ".join(f"{'-' if l['side'] == 'sell' else '+'}{l['symbol']}" for l in r["legs"])
        rows.append({"id": r["client_order_id"], "placed": r["time"][:10], "legs": legs, "contracts": r["qty"],
                     "limit_credit": r["limit_credit"], "max_loss": r["max_loss"], "status": r["live_status"],
                     "fill_credit": r.get("fill_credit"), "note": r["note"]})
    return rows


def main() -> None:
    today = dt.datetime.now(ET).date()
    account = alpaca.account()
    history = alpaca.request("GET", alpaca.TRADE + "/v2/account/portfolio/history", {"period": "1A", "timeframe": "1D"})
    data = build(account, history, alpaca.positions(), today)
    data["test_trades"] = test_rows()
    team: list[dict[str, Any]] = []
    for meeting_path in sorted(glob.glob(os.path.join(HERE, "meetings", "*.json")))[-10:]:
        m = json.load(open(meeting_path))
        team += [{"key": f"{m['date']}-{i:02d}", "meeting": m.get("title", ""), **r} for i, r in enumerate(m["rows"])]
    data["team_log"] = list(reversed(team))[:60]
    src = open(os.path.abspath(__file__)).read()
    meta = [{"label": "ops/dashboard_data.py", "value": src, "type": "code", "lang": "python"},
            {"label": "Input", "value": "Alpaca paper account (equity history, positions); state/SPY/state.json, state/state.json, state/reserve/ledger.jsonl"}]
    os.makedirs(OUT, exist_ok=True)
    for name, rows in data.items():
        with open(os.path.join(OUT, f"{name}.json"), "w") as f:
            json.dump({"rows": rows, "meta": meta}, f, allow_nan=False)
        print(name, len(rows), "rows")


if __name__ == "__main__":
    main()
