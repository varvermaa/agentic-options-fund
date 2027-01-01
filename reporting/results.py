#!/usr/bin/env python3
"""Fund results, extra guardrails (return vs S&P 500, drawdown, profit factor, rules, consistency, AI cost).

  python3 fund.py results               # these metrics only (python3 fund.py metrics report prints everything)
"""
import datetime as dt
import glob
import json
import os
import re
import sys
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from reporting import metrics
from storage import logs

LAST_CLOSE_BEFORE_FIRST_FILL = "2026-12-18"
START_DAY, START_EQUITY = LAST_CLOSE_BEFORE_FIRST_FILL, 100000.0
TBILL_RATE, FIRST_TRADING_DAY = 0.0435, dt.date(2026, 12, 21)
PING_TEXT = "DUET_FIN desk ping (paper only"
USD_PER_MTOK_2026_12_10_IN_OUT_CACHEREAD_WRITE5M_WRITE1H = {"opus": (4.0, 20.0, 0.20, 5.0, 8.0), "sonnet": (2.0, 10.0, 0.10, 2.5, 4.0), "haiku": (0.10, 0.50, 0.01, 0.125, 0.20)}


def tbill_pct(today: dt.date) -> float:
    """Simple T-bill return since the fund's start, in %."""
    return TBILL_RATE * max(0, (today - FIRST_TRADING_DAY).days) / 365 * 100


def fund_days() -> list[dict[str, Any]]:
    """Per trading day since the start: fund value, lowest hourly check, dividend-adjusted SPY."""
    from trading import alpaca, vrp
    today = str(logs.now_et().date())
    h = alpaca.request("GET", alpaca.TRADE + "/v2/account/portfolio/history", {"start": START_DAY + "T00:00:00Z", "timeframe": "1D"})
    eq = {str(dt.datetime.fromtimestamp(t, logs.ET).date()): e for t, e in zip(h["timestamp"], h["equity"], strict=False) if e}
    eq = {d: e for d, e in eq.items() if d >= START_DAY}
    eq[START_DAY] = START_EQUITY
    bars = alpaca._paged(alpaca.DATA + "/v2/stocks/SPY/bars", {"timeframe": "1Day", "start": START_DAY, "adjustment": "all", "feed": "iex", "limit": 1000}, "bars")
    spy = {b["t"][:10]: b["c"] for b in bars}
    if today in spy:
        eq[today] = vrp.payable_equity(float(alpaca.account()["equity"]), alpaca.positions())
    low: dict[str, float] = {}
    for r in logs.rows("equity.jsonl"):
        d = r["time"][:10]
        low[d] = min(low.get(d, r["equity"]), r["equity"])
    return [{"date": d, "value": round(eq[d], 2), "low": round(min(eq[d], low.get(d, eq[d])), 2), "spy": spy[d]} for d in sorted(eq) if d in spy]


def performance(days: list[dict[str, Any]]) -> dict[str, Any]:
    """Return since start for the fund and SPY, the biggest drop from a peak, and whether it was recovered."""
    first, last = days[0], days[-1]
    peak, peak_day, worst = 0.0, "", 0.0
    w: dict[str, str] = {}
    for x in days:
        if x["value"] >= peak:
            if w and not w.get("recovered"):
                w["recovered"] = x["date"]
            peak, peak_day = x["value"], x["date"]
        drop = x["low"] / peak - 1
        if drop < worst:
            worst, w = drop, {"from": peak_day, "to": x["date"]}
    fund, spy = last["value"] / first["value"] - 1, last["spy"] / first["spy"] - 1
    return {"fund": fund, "spy": spy, "excess": fund - spy, "max_drop": worst, "drop": w, "drop_now": last["value"] / peak - 1,
            "days_below_peak": (dt.date.fromisoformat(last["date"]) - dt.date.fromisoformat(peak_day)).days}


def profit_factor(closed: list[dict[str, Any]]) -> float | None:
    """Dollars won / dollars lost; None until there is a loss to divide by."""
    lost = -sum(s["pnl"] for s in closed if s["pnl"] < 0)
    return sum(s["pnl"] for s in closed if s["pnl"] > 0) / lost if lost else None


def break_even_rate(cfg: dict[str, Any]) -> float:
    """Success rate needed if wins close at the profit target and losses at the stop, before fees."""
    return cfg["stop_loss_mult"] / (cfg["stop_loss_mult"] + cfg["take_profit_frac"])


def audit(e: dict[str, Any], cfg: dict[str, Any], today: dt.date) -> list[str]:
    """Desk rules broken, rechecked from what was recorded at the fill, independent of the gate."""
    bad = []
    if e["iv_rv"] is None or e["iv_rv"] < cfg["min_iv_rv_spread"]:
        bad.append("D1")
    if (e["strategy"], e["trend"]) not in (("BULL_PUT_SPREAD", "up"), ("BEAR_CALL_SPREAD", "down")):
        bad.append("D2")
    if not (cfg["min_dte"] <= e["dte"] <= cfg["max_dte"] and cfg["short_delta_min"] <= abs(e["short_delta"]) <= cfg["short_delta_max"]):
        bad.append("D3")
    if e["credit"] < cfg["min_credit_frac"] * e["width"] or e["max_loss"] > e["cap_frac"] * e["equity"] * 1.001:
        bad.append("D4")
    if e["heat_after"] > cfg["max_heat_frac"] * e["equity"]:
        bad.append("D5")
    if e["same_sector"] >= cfg["max_positions_per_sector"]:
        bad.append("D6")
    if (dt.date.fromisoformat(e["expiry"]) - dt.date.fromisoformat(e.get("closed") or str(today))).days < cfg["exit_dte"]:
        bad.append("D7")
    if not e["approved"]:
        bad.append("D8")
    return bad


def rule_rows(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Rules broken per desk trade, by audit or hand tag; client-requested tests are exempt."""
    today, closed = logs.now_et().date(), {t["id"]: t["closed"] for t in metrics.trades()}
    tags: dict[str, list[dict[str, Any]]] = {}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in logs.rows("rule_breaks.jsonl"):
        tags.setdefault(r["trade"], []).append(r)
    for e in logs.rows("entries.jsonl"):
        seen.add(e["trade"])
        mine = tags.get(e["trade"], [])
        bad = list(dict.fromkeys(audit({**e, "closed": closed.get(e["trade"])}, cfg, today) + [r["rule"] for r in mine]))
        out.append({"date": e["time"][:10], "trade": e["trade"], "broken": bad, "note": "; ".join(r["why"] for r in mine)})
    for t, rs in tags.items():
        if t not in seen:
            out.append({"date": rs[0]["time"][:10], "trade": t, "broken": sorted({r["rule"] for r in rs}), "note": "; ".join(r["why"] for r in rs)})
    return out


def answers() -> list[dict[str, Any]]:
    """Logged test answers with the right answer and the run number within that day."""
    key = json.load(open(os.path.join(HERE, "agents", "consistency_key.json")))
    n: dict[tuple[str, str, str], int] = {}
    out: list[dict[str, Any]] = []
    for r in logs.rows("answers.jsonl"):
        k = (r["time"][:10], r["seat"], r["case"])
        n[k] = n.get(k, 0) + 1
        out.append({"date": k[0], "seat": k[1], "case": k[2], "run": n[k], "answer": r["answer"], "right": key[r["case"]], "ok": r["answer"] == key[r["case"]]})
    return out


def consistency(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per seat on its latest test day: cases where every run was right, out of cases tested (pass^k)."""
    out: dict[str, dict[str, Any]] = {}
    for seat in {r["seat"] for r in rows}:
        day = max(r["date"] for r in rows if r["seat"] == seat)
        mine = [r for r in rows if r["seat"] == seat and r["date"] == day]
        cases = {r["case"] for r in mine}
        out[seat] = {"date": day, "cases": len(cases), "passed": sum(all(r["ok"] for r in mine if r["case"] == c) for c in cases)}
    return out


def message_cost(model: str | None, u: dict[str, Any]) -> float:
    name = model or ""
    p = next((v for k, v in USD_PER_MTOK_2026_12_10_IN_OUT_CACHEREAD_WRITE5M_WRITE1H.items() if k in name), None)
    if p is None:
        return 0.0
    w = u.get("cache_creation") or {}
    h1 = w.get("ephemeral_1h_input_tokens", 0)
    m5 = u.get("cache_creation_input_tokens", 0) - h1
    big = 5.0 if "haiku" in name and u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + h1 + m5 > 100000 else 1.0
    return big * (u.get("input_tokens", 0) * p[0] + u.get("output_tokens", 0) * p[1] + u.get("cache_read_input_tokens", 0) * p[2] + m5 * p[3] + h1 * p[4]) / 1e6


def costs(main: list[dict[str, Any]], subs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """USD by day from session records; "desk" counts only turns started by the scheduled desk ping."""
    turns: list[list[Any]] = []
    latest_usage_by_message_id: dict[Any, tuple[str, str | None, dict[str, Any]]] = {}
    for r in main:
        c: Any
        m, c = r.get("message") or {}, (r.get("message") or {}).get("content")
        if r.get("type") == "user":
            tool = isinstance(c, list) and any(b.get("type") == "tool_result" for b in c)
            if not tool:
                turns.append([r["timestamp"], False])
            elif turns and PING_TEXT in json.dumps([b for b in c if b.get("type") == "tool_result"]):
                turns[-1][1] = True
    for r in list(main) + list(subs):
        m = r.get("message") or {}
        if r.get("type") == "assistant" and m.get("usage"):
            latest_usage_by_message_id[m.get("id") or r.get("uuid")] = (r["timestamp"], m.get("model"), m["usage"])
    out: dict[str, dict[str, float]] = {}
    for ts, model, u in latest_usage_by_message_id.values():
        day = str(dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(logs.ET).date())
        x, d = message_cost(model, u), out.setdefault(day, {"desk": 0.0, "all": 0.0})
        d["all"] += x
        started = [t for t in turns if t[0] <= ts]
        if started and started[-1][1]:
            d["desk"] += x
    return out


def daily_costs() -> dict[str, dict[str, float]]:
    """Best known cost per day; saved, because session records vanish with the machine."""
    keep = {}
    path = os.path.join(logs.DIR, "cost.json")
    try:
        keep = json.load(open(path))
    except (OSError, ValueError):
        pass
    root = os.path.expanduser("~/.claude/projects")
    main = [r for p in glob.glob(f"{root}/*/*.jsonl") for r in logs.read_lines(p)]
    subs = [r for p in glob.glob(f"{root}/*/*/subagents/*.jsonl") for r in logs.read_lines(p)]
    for d, v in costs(main, subs).items():
        old = keep.get(d, {"desk": 0, "all": 0})
        keep[d] = {k: round(max(old[k], v[k]), 2) for k in ("desk", "all")}
    os.makedirs(logs.DIR, exist_ok=True)
    json.dump(keep, open(path, "w"), indent=1)
    return {d: v for d, v in keep.items() if d > START_DAY}


def cfg_load() -> dict[str, Any]:
    return json.load(open(os.path.join(HERE, "config", "desk.json")))


def closed_strategies() -> list[dict[str, Any]]:
    return [s for s in metrics.strategies(metrics.trades(), logs.rows("strategies.jsonl")) if not s["open"]]


def report() -> str:
    cfg, out = cfg_load(), []
    pf, shut, cost = profit_factor(closed_strategies()), closed_strategies(), daily_costs()
    try:
        p = performance(fund_days())
        out.append(f"MAIN: fund {p['fund']:+.2%} vs S&P 500 {p['spy']:+.2%} since {START_DAY}: {p['excess'] * 100:+.2f} points")
        d = p["drop"]
        out.append(f"  biggest drop {p['max_drop']:.2%}" + (f" ({d['from']} to {d['to']}, {'recovered ' + d['recovered'] if d.get('recovered') else 'not recovered'})" if d else "")
                   + f"; now {p['drop_now']:.2%} below the peak for {p['days_below_peak']} day(s)")
    except Exception as e:
        out.append(f"MAIN: return vs S&P 500 could not be read: {e}")
    out.append(f"  profit factor {'n/a' if pf is None else f'{pf:.2f}'}; success rate needed to break even about {break_even_rate(cfg):.0%}")
    rules = rule_rows(cfg)
    out.append(f"GUARDRAIL rules: {sum(bool(r['broken']) for r in rules)} of {len(rules)} desk trades broke a rule")
    con = consistency(answers())
    out.append("GUARDRAIL consistency: " + ("; ".join(f"{s} {v['passed']}/{v['cases']} ({v['date']})" for s, v in sorted(con.items())) or "not tested yet"))
    desk, every = sum(v["desk"] for v in cost.values()), sum(v["all"] for v in cost.values())
    out.append(f"GUARDRAIL AI cost at list prices since the start: desk checks ${desk:,.2f}, everything ${every:,.2f}"
               + (f"; per closed strategy ${desk / len(shut):,.2f}" if shut else "; no closed strategy to divide by"))
    return "\n".join(out)


def expense_label(client_order_id: str) -> str:
    weekly = re.match(r"opcost-(\d{4}-W\d{2})", client_order_id)
    if weekly:
        return f"Weekly cost {weekly[1]}"
    return "Opening T-bill purchase" if client_order_id.startswith("reserve-") else "Other T-bill purchase"


def expense_rows() -> list[list[Any]]:
    """One row per SGOV purchase the broker filled, oldest fill first, with the running total spent."""
    from config import firm
    from trading import alpaca
    orders = alpaca.request("GET", alpaca.TRADE + "/v2/orders", {"status": "all", "symbols": firm.COST_FUND, "limit": 500})
    bought = [o for o in orders if o["symbol"] == firm.COST_FUND and o["side"] == "buy" and float(o.get("filled_qty") or 0)]
    filled = sorted(((dt.datetime.fromisoformat(o.get("filled_at") or o.get("updated_at") or o["submitted_at"]).astimezone(logs.ET), o) for o in bought),
                    key=lambda x: x[0])
    rows: list[list[Any]] = []
    total = 0.0
    for when, o in filled:
        shares, price = float(o["filled_qty"]), float(o["filled_avg_price"])
        dollars = round(shares * price, 2)
        total = round(total + dollars, 2)
        rows.append([str(when.date()), expense_label(o["client_order_id"]), dollars, shares, price, total, o["client_order_id"]])
    return rows


if __name__ == "__main__":
    print(report())
