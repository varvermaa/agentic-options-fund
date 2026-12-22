#!/usr/bin/env python3
"""Firm scorecard: primary metric, secondary metrics and guardrails, from logs the code writes (docs/ops/metrics.md).

  python3 ops/metrics.py report                                   # the scorecard
  python3 ops/metrics.py session <seat> ok|fail <seconds> [note]  # the PM logs each LLM seat call (Python cannot see it)
  python3 ops/metrics.py strategy <id> <name> <trade_id>...       # group open trades into one strategy
  python3 ops/metrics.py miss <trade_id> <stage> <why>            # tag a trade hurt by a change the firm missed
  python3 ops/metrics.py rule <trade_id> <rule> <why>             # tag a rule break the audit cannot see
  python3 ops/metrics.py answer <seat> <case> APPROVE|VETO        # one consistency-test answer
Logging never raises: a broken metric must not stop a trade or an exit.
"""
import datetime as dt
import glob
import json
import os
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
ET = ZoneInfo("America/New_York")
DIR = os.path.join(HERE, "state", "metrics")
# pipeline stage -> seat that owns it, in pipeline order
STAGES = {"event-check": "event-analyst", "data": "quant-researcher", "risk-check": "risk-manager", "schedule": "code-engineer",
          "monitoring": "portfolio-manager", "price-gap": "risk-manager", "execution": "execution-trader"}
SEATS = ["portfolio-manager", "quant-researcher", "risk-manager", "event-analyst", "code-engineer", "execution-trader", "crowd-panel",
         "data-analyst", "data-engineer", "data-scientist"]
PING_HOURS, PING_MIN, GRACE_MIN = range(10, 16), 35, 20
MIN_BASELINE, MIN_CALLS = 50, 20
MAX_FAIL_RATE, MAX_SLOW_RATE = 0.02, 0.10   # 5% of calls are over their own p95 by definition, so the alert is at twice that
OVERSHOOT = 1.10                            # a stop that closes over 10% past its trigger counts as a miss


def _now():
    return dt.datetime.now(ET)


def _write(name, row):
    try:
        os.makedirs(DIR, exist_ok=True)
        with open(os.path.join(DIR, name), "a") as f:
            f.write(json.dumps({"time": _now().isoformat(timespec="seconds"), **row}, default=str) + "\n")
    except Exception:
        pass


def _read(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def rows(name):
    return _read(os.path.join(DIR, name))


# ---------------------------------------------------------------- writers
def api_kind(method, url):
    """(kind, seat) for an Alpaca URL: the seat is the owner of that data, not a separate login."""
    path = url.split("?")[0]
    if "/orders" in path:
        return ("order-read" if method == "GET" else "order-write"), "execution-trader"
    if "/news" in path:
        return "news", "event-analyst"
    if "data.alpaca.markets" in path:
        return ("option-data" if "/options/" in path else "stock-data"), "quant-researcher"
    if "/contracts" in path:
        return "contracts", "quant-researcher"
    if "/clock" in path or "/calendar" in path:
        return "clock", "code-engineer"
    return "account", "risk-manager"


def log_api(method, url, seconds, ok, attempts, error=""):
    kind, seat = api_kind(method, url)
    _write(f"api_{_now():%Y%m}.jsonl", {"kind": kind, "seat": seat, "ms": round(seconds * 1000), "ok": ok, "attempts": attempts, "error": str(error)[:160]})


def log_session(seat, job, ok, seconds, note=""):
    _write("sessions.jsonl", {"seat": seat, "job": job, "ok": ok, "sec": round(seconds, 1), "note": str(note)[:200]})


def log_signal(trade, code):
    _write("signals.jsonl", {"trade": trade, "code": code})


def log_miss(trade, stage, why, source="manual"):
    if stage not in STAGES:
        raise SystemExit(f"unknown stage {stage}; use one of {', '.join(STAGES)}")
    _write("misses.jsonl", {"trade": trade, "stage": stage, "seat": STAGES[stage], "why": why, "source": source})


def stop_miss(credit, debit, stop_mult, signals, missed_slot):
    """Stage that let a stop close more than 10% past its trigger, or None. signals: codes logged by EARLIER pings."""
    if debit - credit <= OVERSHOOT * stop_mult * credit:
        return None
    if any(s == "STOP_LOSS" for s in signals):
        return "execution"      # an earlier ping saw it and the close did not fill
    if signals and signals[-1] == "NO_QUOTE":
        return "data"
    return "schedule" if missed_slot else "price-gap"


def check_stop(trade, credit, debit, cfg):
    """Called after a STOP_LOSS close; tags an automatic miss. The signal of the current ping is the last one logged."""
    try:
        now = _now()
        codes = [s["code"] for s in rows("signals.jsonl") if s["trade"] == trade][:-1]
        stage = stop_miss(credit, debit, cfg["stop_loss_mult"], codes, bool(missed_pings(now.date(), now)))
        if stage:
            log_miss(trade, stage, f"stop at loss {cfg['stop_loss_mult'] * credit:.2f}/sh, closed at {debit - credit:.2f}/sh", "auto")
    except Exception:
        pass


# ---------------------------------------------------------------- readers
def trades():
    """Every closed trade: {id, strategy, pnl net of fees, orders, test}."""
    out = []
    for i, r in enumerate(_read(os.path.join(HERE, "state", "desk", "closed.jsonl"))):
        out.append({"id": r.get("id") or f"desk-{i}", "strategy": "desk " + ((r.get("scenario") or "unknown").split("|")[0]), "pnl": r["pnl"], "orders": 2, "closed": r["date"]})
    for sleeve, p in (("ANT weekly", "state/state.json"), ("SPY weekly", "state/SPY/state.json")):
        try:
            closed = json.load(open(os.path.join(HERE, p))).get("closed", [])
        except (OSError, ValueError):
            closed = []
        for c in closed:
            out.append({"id": f"{sleeve} #{c['id']}", "strategy": f"{sleeve} {c.get('structure', '')}".strip(), "pnl": c["pnl"],
                        "orders": 1 if c.get("exit_fill_source") == "settlement" else 2, "closed": c["closed"][:10]})
    for r in _read(os.path.join(HERE, "state", "TEST", "orders.jsonl")):
        if r.get("closes") and r.get("pnl") is not None:
            out.append({"id": r["closes"], "strategy": "test put_credit_spread" if r["legs"][0]["symbol"][-9] == "P" else "test call_credit_spread",
                        "pnl": r["pnl"], "orders": 2, "closed": r["time"][:10]})
    return out


def open_trades():
    """Ids of trades that are open now (desk book, weekly sleeves, filled tests)."""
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
    sys.path.insert(0, os.path.join(HERE, "ops"))
    import test_trade
    from antpaper import alpaca
    out += [t["client_order_id"] for t in test_trade.open_spreads(alpaca.positions())]
    return [x for x in dict.fromkeys(out) if x not in done]


def link(sid, name, ids, open_ids, existing):
    """Rows that put open trades into strategy sid. Refuses closed trades, so results cannot be regrouped afterwards."""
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


def log_strategy(sid, name, trade):
    _write("strategies.jsonl", {"strategy_id": sid, "name": name, "trade": trade})


def strategies(ts, links, open_ids=()):
    """One row per deployed strategy: linked trades together, any other trade as a strategy of its own.
    A strategy is closed once every trade in it is closed; its result is the sum of its trades."""
    by_id, groups, linked = {t["id"]: t for t in ts}, {}, set()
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


def score(ts, links=(), open_ids=()):
    """Primary: winning strategies / closed strategies (net P&L of all trades in it, after fees, above zero)."""
    def one(xs):
        wins, pnl, orders = sum(x["pnl"] > 0 for x in xs), sum(x["pnl"] for x in xs), sum(x["orders"] for x in xs)
        return {"closed": len(xs), "wins": wins, "success_rate": wins / len(xs) if xs else None, "revenue": round(pnl, 2),
                "revenue_per_order": round(pnl / orders, 2) if orders else None}
    every = strategies(ts, links, open_ids)
    shut = [s for s in every if not s["open"]]
    by = {n: one([s for s in shut if s["name"] == n]) for n in sorted({s["name"] for s in shut})}
    return {"total": one(shut), "types": by, "types_in_profit": sum(v["revenue"] > 0 for v in by.values()),
            "open": [s for s in every if s["open"]], "trades": len(ts), "trade_wins": sum(t["pnl"] > 0 for t in ts),
            "revenue_all_trades": round(sum(t["pnl"] for t in ts), 2)}


def miss_losses(ts, misses):
    """Losing trades with a miss, each counted once at its first-tagged (root) stage; open = tagged but not closed yet."""
    pnl, seen = {t["id"]: t["pnl"] for t in ts}, set()
    out = {"count": 0, "dollars": 0.0, "by_stage": {s: {"count": 0, "dollars": 0.0} for s in STAGES}, "open": []}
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


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, -(-len(xs) * 95 // 100) - 1)]


def api_health(calls, day):
    """Per seat: today's calls, failures and share slower than the p95 of earlier days (same kind of call)."""
    today = [c for c in calls if c["time"][:10] == str(day)]
    base = {}
    for c in calls:
        if c["ok"] and c["time"][:10] < str(day):
            base.setdefault(c["kind"], []).append(c["ms"])
    limit = {k: p95(v[-500:]) for k, v in base.items() if len(v) >= MIN_BASELINE}
    out = {}
    for c in today:
        s = out.setdefault(c["seat"], {"calls": 0, "failed": 0, "order_failed": 0, "judged": 0, "slow": 0})
        s["calls"] += 1
        s["failed"] += not c["ok"]
        s["order_failed"] += (not c["ok"]) and c["kind"] == "order-write"
        if c["kind"] in limit:
            s["judged"] += 1
            s["slow"] += c["ms"] > limit[c["kind"]]
    return out, limit


def missed_slots(pings, day, close, now, started):
    """Hourly slots on a trading day with no successful ping from 5 minutes before to 20 minutes after."""
    out = []
    for h in PING_HOURS:
        slot = dt.datetime(day.year, day.month, day.day, h, PING_MIN, tzinfo=ET)
        end = slot + dt.timedelta(minutes=GRACE_MIN)
        if slot >= close or slot < started or end > now:
            continue
        if not any(slot - dt.timedelta(minutes=5) <= p <= end for p in pings):
            out.append(f"{h}:{PING_MIN}")
    return out


def missed_pings(day, now=None):
    from antpaper import alpaca
    now, ses = now or _now(), rows("sessions.jsonl")
    if not ses:
        return []
    cal = [c for c in alpaca.request("GET", alpaca.TRADE + "/v2/calendar", {"start": day, "end": day}) or [] if c["date"] == str(day)]
    if not cal:
        return []
    close = dt.datetime.fromisoformat(f"{day}T{cal[0]['close']}").replace(tzinfo=ET)
    pings = [dt.datetime.fromisoformat(s["time"]) - dt.timedelta(seconds=s["sec"]) for s in ses if s["job"] == "ping" and s["ok"]]
    return missed_slots(pings, day, close, now, dt.datetime.fromisoformat(ses[0]["time"]))


def api_calls():
    return [c for p in sorted(glob.glob(os.path.join(DIR, "api_*.jsonl")))[-2:] for c in _read(p)]


def previous_day(day, ses):
    """Last logged day before this one, so slots after the final check of a day are still caught the next day."""
    days = [s["time"][:10] for s in ses if s["time"][:10] < str(day)]
    return dt.date.fromisoformat(max(days)) if days else None


def breaches(day=None):
    """Plain-language guardrail alerts for one day; empty when all is well."""
    day, out = day or _now().date(), []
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
    first = previous_day(day, ses) or day   # also walks days with no log at all: a fully missed day is the worst miss
    for d in [day - dt.timedelta(days=n) for n in range(min((day - first).days, 10), -1, -1)]:
        gone = missed_pings(d)
        if gone:
            out.append(f"code-engineer: hourly check missed on {d} at {', '.join(gone)} ET")
    new = [m for m in rows("misses.jsonl") if m["time"][:10] == str(day)]
    out += [f"missed change at {m['stage']} ({m['seat']}) on {m['trade']}: {m['why'][:100]}" for m in new]
    return out


def report():
    ts, day = trades(), _now().date()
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
    out += [f"  {k} ({STAGES[k]}): {v['count']} (${v['dollars']:+,.2f})" for k, v in m["by_stage"].items()]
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
        _write("answers.jsonl", {"seat": a[1], "case": a[2], "answer": a[3]})
    elif a[:1] == ["rule"] and len(a) >= 4:
        _write("rule_breaks.jsonl", {"trade": a[1], "rule": a[2], "why": " ".join(a[3:])})
    elif a[:1] == ["miss"] and len(a) >= 4:
        log_miss(a[1], a[2], " ".join(a[3:]))
    elif a in ([], ["report"]):
        import results
        print(results.report())
        print(report())
    else:
        sys.exit(__doc__)
