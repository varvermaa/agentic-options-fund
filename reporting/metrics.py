#!/usr/bin/env python3
"""Firm scorecard: primary metric, secondary metrics and guardrails, from logs the code writes.

  python3 fund.py metrics report                                   # the scorecard
  python3 fund.py metrics session <seat> ok|fail <seconds> [note]  # the PM logs each LLM seat call (Python cannot see it)
  python3 fund.py metrics strategy <id> <name> <trade_id>...       # group open trades into one strategy
  python3 fund.py metrics miss <trade_id> <stage> <why>            # tag a trade hurt by a change the firm missed
  python3 fund.py metrics rule <trade_id> <rule> <why>             # tag a rule break the audit cannot see
  python3 fund.py metrics answer <seat> <case> APPROVE|VETO        # one consistency-test answer
"""
import datetime as dt
import glob
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from config.firm import SEATS
from storage.logs import DIR, STAGE_OWNERS, log_miss, log_session, log_strategy, now_et, read_lines, rows, write
from trading.misses import missed_pings

MIN_BASELINE, MIN_CALLS = 50, 20
SHARE_OVER_P95_BY_DEFINITION = 0.05
MAX_FAIL_RATE, MAX_SLOW_RATE = 0.02, 2 * SHARE_OVER_P95_BY_DEFINITION


def trades() -> list[dict[str, Any]]:
    """Every closed trade, with pnl net of fees."""
    out: list[dict[str, Any]] = []
    for i, r in enumerate(read_lines(os.path.join(HERE, "state", "desk", "closed.jsonl"))):
        out.append({"id": r.get("id") or f"desk-{i}", "strategy": "desk " + ((r.get("scenario") or "unknown").split("|")[0]), "pnl": r["pnl"], "orders": 2, "closed": r["date"]})
    for sleeve, p in (("ANT weekly", "state/state.json"), ("SPY weekly", "state/SPY/state.json")):
        try:
            closed = json.load(open(os.path.join(HERE, p))).get("closed", [])
        except (OSError, ValueError):
            closed = []
        for c in closed:
            out.append({"id": f"{sleeve} #{c['id']}", "strategy": f"{sleeve} {c.get('structure', '')}".strip(), "pnl": c["pnl"],
                        "orders": 1 if c.get("exit_fill_source") == "settlement" else 2, "closed": c["closed"][:10]})
    for r in read_lines(os.path.join(HERE, "state", "TEST", "orders.jsonl")):
        if r.get("closes") and r.get("pnl") is not None:
            out.append({"id": r["closes"], "strategy": "test put_credit_spread" if r["legs"][0]["symbol"][-9] == "P" else "test call_credit_spread",
                        "pnl": r["pnl"], "orders": 2, "closed": r["time"][:10]})
    return out


def open_trades() -> list[str]:
    """Ids of trades open now: desk book, weekly sleeves, filled tests."""
    done, out = {t["id"] for t in trades()}, []
    try:
        out += [b["client_order_id"] for b in json.load(open(os.path.join(HERE, "state", "desk", "book.json"))).values()]
    except (OSError, ValueError):
        pass
    for sleeve, p in (("ANT weekly", "state/state.json"), ("SPY weekly", "state/SPY/state.json")):
        try:
            out += [f"{sleeve} #{x['id']}" for x in json.load(open(os.path.join(HERE, p))).get("positions", [])]
        except (OSError, ValueError):
            pass
    from trading import alpaca, test_trade
    out += [t["client_order_id"] for t in test_trade.open_spreads(alpaca.positions())]
    return [x for x in dict.fromkeys(out) if x not in done]


def link(sid: str, name: str, ids: Sequence[str], open_ids: Sequence[str], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Refuses closed trades, so results cannot be regrouped afterwards."""
    taken = {r["trade"]: r["strategy_id"] for r in existing}
    for t in ids:
        if t not in open_ids:
            raise SystemExit(f"{t} is not an open trade; group trades before they close. Open: {', '.join(open_ids) or 'none'}")
        if t in taken:
            raise SystemExit(f"{t} already belongs to strategy {taken[t]}")
    names = {r["name"] for r in existing if r["strategy_id"] == sid}
    if names and names != {name}:
        raise SystemExit(f"strategy {sid} is already named {names.pop()}")
    return [{"strategy_id": sid, "name": name, "trade": t} for t in ids]


def strategies(ts: list[dict[str, Any]], links: Sequence[dict[str, Any]], open_ids: Sequence[str] = ()) -> list[dict[str, Any]]:
    """One row per strategy (an unlinked trade is its own); closed once every trade in it is, result = their sum."""
    by_id = {t["id"]: t for t in ts}
    groups: dict[str, dict[str, Any]] = {}
    linked: set[str] = set()
    for r in links:
        if r["trade"] not in linked:
            linked.add(r["trade"])
            groups.setdefault(r["strategy_id"], {"name": r["name"], "ids": []})["ids"].append(r["trade"])
    for t in ts:
        if t["id"] not in linked:
            groups[t["id"]] = {"name": t["strategy"], "ids": [t["id"]]}
    for x in open_ids:
        if x not in linked:
            groups[x] = {"name": "single trade", "ids": [x]}
    out = []
    for sid, g in groups.items():
        done = [by_id[x] for x in g["ids"] if x in by_id]
        out.append({"id": sid, "name": g["name"], "trades": len(g["ids"]), "open": len(g["ids"]) - len(done),
                    "pnl": round(sum(t["pnl"] for t in done), 2), "orders": sum(t["orders"] for t in done)})
    return out


def score(ts: list[dict[str, Any]], links: Sequence[dict[str, Any]] = (), open_ids: Sequence[str] = ()) -> dict[str, Any]:
    """Primary metric: winning / closed strategies, a win being net P&L after fees above zero."""
    def one(xs: list[dict[str, Any]]) -> dict[str, Any]:
        wins, pnl, orders = sum(x["pnl"] > 0 for x in xs), sum(x["pnl"] for x in xs), sum(x["orders"] for x in xs)
        return {"closed": len(xs), "wins": wins, "success_rate": wins / len(xs) if xs else None, "revenue": round(pnl, 2),
                "revenue_per_order": round(pnl / orders, 2) if orders else None}
    every = strategies(ts, links, open_ids)
    shut = [s for s in every if not s["open"]]
    by = {n: one([s for s in shut if s["name"] == n]) for n in sorted({s["name"] for s in shut})}
    return {"total": one(shut), "types": by, "types_in_profit": sum(v["revenue"] > 0 for v in by.values()),
            "open": [s for s in every if s["open"]], "trades": len(ts), "trade_wins": sum(t["pnl"] > 0 for t in ts),
            "revenue_all_trades": round(sum(t["pnl"] for t in ts), 2)}


def miss_losses(ts: list[dict[str, Any]], misses: list[dict[str, Any]]) -> dict[str, Any]:
    """Losing trades with a miss, counted once at the first-tagged (root) stage; open = not closed yet."""
    pnl = {t["id"]: t["pnl"] for t in ts}
    seen: set[str] = set()
    out: dict[str, Any] = {"count": 0, "dollars": 0.0, "by_stage": {s: {"count": 0, "dollars": 0.0} for s in STAGE_OWNERS}, "open": []}
    for m in misses:
        if m["trade"] in seen:
            continue
        seen.add(m["trade"])
        if m["trade"] not in pnl:
            out["open"].append(m)
        elif pnl[m["trade"]] < 0:
            for d in (out, out["by_stage"][m["stage"]]):
                d["count"] += 1
                d["dollars"] = round(d["dollars"] + pnl[m["trade"]], 2)
    return out


def p95(xs: Sequence[float]) -> float:
    xs = sorted(xs)
    return xs[max(0, -(-len(xs) * 95 // 100) - 1)]


def api_health(calls: list[dict[str, Any]], day: dt.date) -> tuple[dict[str, dict[str, int]], dict[str, float]]:
    """(per-seat counts for day, p95 ms per kind of call from earlier days)."""
    today = [c for c in calls if c["time"][:10] == str(day)]
    base: dict[str, list[float]] = {}
    for c in calls:
        if c["ok"] and c["time"][:10] < str(day):
            base.setdefault(c["kind"], []).append(c["ms"])
    limit = {k: p95(v[-500:]) for k, v in base.items() if len(v) >= MIN_BASELINE}
    out: dict[str, dict[str, int]] = {}
    for c in today:
        s = out.setdefault(c["seat"], {"calls": 0, "failed": 0, "order_failed": 0, "judged": 0, "slow": 0})
        s["calls"] += 1
        s["failed"] += not c["ok"]
        s["order_failed"] += (not c["ok"]) and c["kind"] == "order-write"
        if c["kind"] in limit:
            s["judged"] += 1
            s["slow"] += c["ms"] > limit[c["kind"]]
    return out, limit


def api_calls() -> list[dict[str, Any]]:
    return [c for p in sorted(glob.glob(os.path.join(DIR, "api_*.jsonl")))[-2:] for c in read_lines(p)]


def previous_day(day: dt.date, ses: list[dict[str, Any]]) -> dt.date | None:
    """Last logged day before this one, so slots after a day's final check are still caught the next day."""
    days = [s["time"][:10] for s in ses if s["time"][:10] < str(day)]
    return dt.date.fromisoformat(max(days)) if days else None


def days_to_check_including_unlogged(day: dt.date, ses: list[dict[str, Any]]) -> list[dt.date]:
    first = previous_day(day, ses) or day
    return [day - dt.timedelta(days=n) for n in range(min((day - first).days, 10), -1, -1)]


def breaches(day: dt.date | None = None) -> list[str]:
    """Plain-language guardrail alerts for one day; empty when all is well."""
    day = day or now_et().date()
    out: list[str] = []
    health, _ = api_health(api_calls(), day)
    ses = rows("sessions.jsonl")
    for seat in SEATS:
        bad = [s for s in ses if s["seat"] == seat and not s["ok"] and s["time"][:10] == str(day)]
        if bad:
            out.append(f"{seat}: {len(bad)} failed session(s), last: {bad[-1]['job']} {bad[-1]['note'][:80]}")
        h = health.get(seat)
        if h and (h["order_failed"] or (h["calls"] >= MIN_CALLS and h["failed"] / h["calls"] > MAX_FAIL_RATE)):
            out.append(f"{seat}: {h['failed']} of {h['calls']} API calls failed")
        if h and h["judged"] >= MIN_CALLS and h["slow"] / h["judged"] > MAX_SLOW_RATE:
            out.append(f"{seat}: {h['slow']} of {h['judged']} API calls slower than the normal p95")
    for d in days_to_check_including_unlogged(day, ses):
        gone = missed_pings(d)
        if gone:
            out.append(f"code-engineer: hourly check missed on {d} at {', '.join(gone)} ET")
    new = [m for m in rows("misses.jsonl") if m["time"][:10] == str(day)]
    out += [f"missed change at {m['stage']} ({m['seat']}) on {m['trade']}: {m['why'][:100]}" for m in new]
    return out


def report() -> str:
    ts, day = trades(), now_et().date()
    try:
        now_open = open_trades()
    except Exception as e:
        now_open = []
        print(f"note: open trades could not be read: {e}")
    s, m = score(ts, rows("strategies.jsonl"), now_open), miss_losses(ts, rows("misses.jsonl"))
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"
    line = lambda n, v: f"  {n}: {v['wins']}/{v['closed']} strategies won ({pct(v['success_rate'])}); revenue ${v['revenue']:+,.2f}; per order " + \
        ("n/a" if v["revenue_per_order"] is None else f"${v['revenue_per_order']:+,.2f}")
    out = ["PRIMARY: winning strategies / closed strategies (net of fees)", line("All strategies", s["total"])]
    out += [line(k, v) for k, v in s["types"].items()]
    out.append(f"  Strategy types in profit: {s['types_in_profit']}/{len(s['types'])}")
    out.append(f"SECONDARY: total revenue ${s['revenue_all_trades']:+,.2f} from {s['trades']} closed trades ({s['trade_wins']} won)")
    out += [f"  open strategy {x['id']} ({x['name']}): {x['open']} of {x['trades']} trade(s) open, closed so far ${x['pnl']:+,.2f}" for x in s["open"]]
    out.append(f"GUARDRAIL losses from missed changes: {m['count']} (${m['dollars']:+,.2f}); still open: {len(m['open'])}")
    out += [f"  {k} ({STAGE_OWNERS[k]}): {v['count']} (${v['dollars']:+,.2f})" for k, v in m["by_stage"].items()]
    out += [f"  open: {x['trade']} at {x['stage']}: {x['why']}" for x in m["open"]]
    health, limit = api_health(api_calls(), day)
    out.append(f"GUARDRAIL agents, {day}")
    ses = [x for x in rows("sessions.jsonl") if x["time"][:10] == str(day)]
    for seat in SEATS:
        h, mine = health.get(seat, {}), [x for x in ses if x["seat"] == seat]
        slow = f"{h['slow']}/{h['judged']} over p95" if h.get("judged") else "p95 baseline not ready"
        out.append(f"  {seat}: sessions {len(mine)}, failed {sum(not x['ok'] for x in mine)}; "
                   + (f"API calls {h['calls']}, failed {h['failed']}, {slow}" if h else "no API calls"))
    out.append("  p95 limits (ms): " + (", ".join(f"{k} {v}" for k, v in sorted(limit.items())) or f"none yet, needs {MIN_BASELINE} calls per kind from an earlier day"))
    b = breaches(day)
    out += ["ALERTS"] + [f"  - {x}" for x in b] if b else ["ALERTS: none"]
    return "\n".join(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["session"] and len(a) >= 4 and a[1] in SEATS and a[2] in ("ok", "fail"):
        log_session(a[1], "llm", a[2] == "ok", float(a[3]), " ".join(a[4:]))
    elif a[:1] == ["strategy"] and len(a) >= 4:
        for r in link(a[1], a[2], a[3:], open_trades(), rows("strategies.jsonl")):
            log_strategy(r["strategy_id"], r["name"], r["trade"])
    elif a[:1] == ["answer"] and len(a) == 4 and a[1] in SEATS and a[3] in ("APPROVE", "VETO"):
        write("answers.jsonl", {"seat": a[1], "case": a[2], "answer": a[3]})
    elif a[:1] == ["rule"] and len(a) >= 4:
        write("rule_breaks.jsonl", {"trade": a[1], "rule": a[2], "why": " ".join(a[3:])})
    elif a[:1] == ["miss"] and len(a) >= 4:
        log_miss(a[1], a[2], " ".join(a[3:]))
    elif a in ([], ["report"]):
        from reporting import results
        print(results.report())
        print(report())
    else:
        sys.exit(__doc__)
