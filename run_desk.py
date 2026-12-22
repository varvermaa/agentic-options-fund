#!/usr/bin/env python3
"""DUET_FIN desk v2: a cheap, deterministic ping that wakes the LLM team only when a guardrail or a decision needs it.

  python3 run_desk.py ping                 # hourly in market hours; prints QUIET (exit 0) or WAKE <reasons> (exit 10)
  python3 run_desk.py ping --dry           # screen now, place nothing, write nothing (weekend check)
  python3 run_desk.py execute <decision.json> [--dry]    # JSON decision -> hard gate -> paper order
  python3 run_desk.py debrief              # the 3-line client debrief; queues the Daily debrief sheet row
  python3 run_desk.py queue | queue-clear  # rows waiting for the Google Sheet log (normal path: ops/sheet.py)

What the ping does with no LLM: fund checks (drawdown, kill switch, heat), automatic exits (50% profit,
1.75x credit stop, 7 DTE) on spreads the desk manages, and, once a day in the last 30 minutes before the
close, the VRP screen (docs/rules/desk.md). It wakes the LLM only for: candidates to review, an exit that
ran or failed, an alarm (unpaired legs, heat over the cap, drawdown), or the once-a-day debrief.
Paper only: orders go through antpaper/alpaca.py, which refuses any other host.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "ops"))
from antpaper import alpaca, events, execute, vrp  # noqa: E402
import metrics  # noqa: E402

ET = ZoneInfo("America/New_York")
STATE = os.path.join(HERE, "state", "desk")
START_EQUITY, DRAWDOWN_HALT = 100000.0, 0.15
LIVE_TEST = ("new", "accepted", "pending_new", "partially_filled", "filled")
RULES_VERSION = "v2.2.0"


# ---------------------------------------------------------------- small helpers
def cfg_load():
    with open(os.path.join(HERE, "desk.json")) as f:
        return json.load(f)


def jload(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def jsave(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=str)


def day_file(day):
    return os.path.join(STATE, f"day_{day:%Y%m%d}.json")


def day_load(day):
    return jload(day_file(day), {"screened": False, "debriefed": False, "actions": [], "candidates": []})


def queue_add(item):
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "sheet_queue.jsonl"), "a") as f:
        f.write(json.dumps(item) + "\n")


def queue_rows(tab, row):
    queue_add({"op": "append", "tab": tab, "row": row})


def queue_read():
    p = os.path.join(STATE, "sheet_queue.jsonl")
    if not os.path.exists(p):
        return {"appends": {}, "updates": []}
    out = {"appends": {}, "updates": []}
    with open(p) as f:
        for line in f:
            if not line.strip():
                continue
            it = json.loads(line)
            if it["op"] == "append":
                out["appends"].setdefault(it["tab"], []).append(it["row"])
            else:
                out["updates"].append(it)
    return out


def sector_of(cfg, root):
    return next((u["sector"] for u in cfg["universe"] if u["symbol"] == root), root)


def in_window(clock, cfg, now):
    if not clock.get("is_open"):
        return False, None
    mins = (dt.datetime.fromisoformat(clock["next_close"]) - now).total_seconds() / 60
    return 0 < mins <= cfg["trade_window_min"], mins


def leg_quotes(symbols):
    out = {}
    for i in range(0, len(symbols), 100):
        r = alpaca.request("GET", alpaca.DATA + "/v1beta1/options/snapshots",
                           {"symbols": ",".join(symbols[i:i + 100]), "feed": "indicative"})
        for s, v in (r.get("snapshots") or {}).items():
            q = v.get("latestQuote") or {}
            out[s] = {"bid": float(q.get("bp") or 0), "ask": float(q.get("ap") or 0)}
    return out


# ---------------------------------------------------------------- the book: desk-managed vs sleeves vs tests
def legacy_legs():
    """Signed leg quantities held by the weekly sleeves' own books (run_daily.py manages those)."""
    have = {}
    for path in ("state/state.json", "state/SPY/state.json"):
        for p in (jload(os.path.join(HERE, path), {}) or {}).get("positions") or []:
            for l in p["legs"]:
                have[l["symbol"]] = have.get(l["symbol"], 0) + (p["contracts"] if l["side"] == "buy" else -p["contracts"])
    return have


def other_risk(cfg):
    """Open max loss that the desk does not manage but must count: sleeve positions and live test orders."""
    rows = []
    for path in ("state/state.json", "state/SPY/state.json"):
        for p in (jload(os.path.join(HERE, path), {}) or {}).get("positions") or []:
            root = vrp.parse_occ(p["legs"][0]["symbol"])["root"]
            rows.append({"ticker": root, "sector": sector_of(cfg, root), "max_loss": float(p["max_loss"]), "source": "sleeve"})
    try:
        import test_trade
        recs = test_trade.status()
        held = {t["client_order_id"] for t in test_trade.open_spreads(alpaca.positions(), recs)}
        for r in recs:
            if not r.get("closes") and (r["live_status"] in LIVE_TEST[:-1] or r["client_order_id"] in held):
                root = vrp.parse_occ(r["legs"][0]["symbol"])["root"]
                rows.append({"ticker": root, "sector": sector_of(cfg, root), "max_loss": float(r["max_loss"]), "source": "test"})
    except Exception:
        pass
    return rows


def managed_book(positions, cfg):
    sub = dict(legacy_legs())
    try:
        import test_trade
        for s, q in test_trade.holdings().items():
            sub[s] = sub.get(s, 0) + q
    except Exception:
        pass
    mine = []
    for row in positions:
        if row.get("asset_class") != "us_option":
            continue
        q = int(float(row["qty"])) - sub.get(row["symbol"], 0)
        if q:
            mine.append({**row, "qty": q})
    return vrp.spreads_from_positions(mine, cfg)


def open_risk_rows(spreads, cfg):
    return [{"ticker": s["ticker"], "sector": s["sector"], "max_loss": s["max_loss"], "source": "desk"} for s in spreads] + other_risk(cfg)


# ---------------------------------------------------------------- logging rows (columns match the Google Sheet)
def decision_row(day, ticker, sector, strategy, expiry, short_k, long_k, n, decision, conf, catalyst, veto, why, rules, m, credit, max_loss, be, lever):
    return [day.isoformat(), "Desk", ticker, {"BULL_PUT_SPREAD": "Put credit spread", "BEAR_CALL_SPREAD": "Call credit spread"}.get(strategy, strategy or ""),
            expiry or "", short_k if short_k is not None else "", long_k if long_k is not None else "", "", n if n else "", decision,
            round(conf / 100, 2) if conf is not None else "", bool(catalyst), sector, "; ".join(veto), why, rules,
            round(m["iv30"] / m["rv30"], 2) if m.get("iv30") and m.get("rv30") else "",
            f"VRP {m['iv_rv_spread'] * 100:+.1f} pts (30d)" if m.get("iv_rv_spread") is not None else "",
            m.get("trend", ""), round(m["iv30"], 4) if m.get("iv30") else "", round(m["rv30"], 4) if m.get("rv30") else "",
            credit if credit is not None else "", "", max_loss if max_loss is not None else "", be if be is not None else "", "", lever, RULES_VERSION, False]


def order_row(day, client_id, oid, legs_txt, qty, limit, fill, status, filled_at, note):
    return [day.isoformat(), "Desk", client_id, oid, legs_txt, qty, "Multi-leg limit ladder (R16)", limit, fill if fill is not None else "", "",
            status, filled_at or "", False, note]


def position_row(day, client_id, c, n, credit, max_loss, scenario, lever):
    legs = f"Sell {c['short_symbol']} / Buy {c['long_symbol']}"
    return [day.isoformat(), "Desk", client_id, c["ticker"], "Put credit spread" if c["strategy"] == "BULL_PUT_SPREAD" else "Call credit spread",
            legs, c["expiration"], c["short_strike"], c["long_strike"], n, credit, max_loss, scenario, lever, "", "", "", "", "", "", False]


# ---------------------------------------------------------------- exits (no LLM)
def closed_trades():
    """Closed desk trades (scenario, net pnl) that earn or lose sizing tiers."""
    p = os.path.join(STATE, "closed.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p) if l.strip()]


def test_alerts(positions, cfg, today, act=False):
    """D7 on TEST spreads. act=True also closes them through the price ladder. Returns (alerts, marks)."""
    import test_trade
    tests = test_trade.open_spreads(positions)
    quotes = leg_quotes([t[k] for t in tests for k in ("short_symbol", "long_symbol")]) if tests else {}
    alerts, marks = [], []
    for t in tests:
        a, b = vrp.mid(quotes.get(t["short_symbol"])), vrp.mid(quotes.get(t["long_symbol"]))
        if a is None or b is None:
            alerts.append(f"{t['client_order_id']}: no two-sided quote, stop cannot be checked")
            metrics.log_signal(t["client_order_id"], "NO_QUOTE")
        else:
            marks.append(f"test {t['ticker']} P&L ${(t['entry_credit'] - a + b) * 100 * t['contracts']:+,.0f}")
        sig = vrp.exit_signal(t, quotes, today, cfg)
        if sig:
            metrics.log_signal(t["client_order_id"], sig[0])
            note = f"{t['client_order_id']} {sig[0]}: {sig[1]}"
            if act:
                res = test_trade.close(t["client_order_id"], cfg, quotes)
                note += f"; close {res['status']}"
                if res["status"] == "filled":
                    note += f" at {-res['net']:.2f}, P&L ${res['pnl']:,.2f} after fees"
                    queue_add({"op": "update", "tab": "Positions & exits", "match": t["client_order_id"],
                               "cells": {"O": today.isoformat(), "P": f"{sig[0]}: {sig[1]}", "Q": round(-res["net"], 2)}})
                    row = order_row(today, res["client_order_id"], res.get("order_id"), f"Buy {t['short_symbol']} / Sell {t['long_symbol']}", t["contracts"],
                                    res["ladder"][0] if res.get("ladder") else "", round(res["net"], 2), "filled", res.get("filled_at"), f"Automatic TEST exit {sig[0]}")
                    row[1], row[12] = t["ticker"], True
                    queue_rows("Orders & fills", row)
            alerts.append(note)
    return alerts, marks


def run_exits(spreads, cfg, today, dry):
    done = []
    if not spreads:
        return done
    quotes = leg_quotes([s[k] for s in spreads for k in ("short_symbol", "long_symbol")])
    book = jload(os.path.join(STATE, "book.json"), {})
    for s in spreads:
        sig = vrp.exit_signal(s, quotes, today, cfg)
        tid = book.get(f"{s['short_symbol']}|{s['long_symbol']}", {}).get("client_order_id") or s["short_symbol"]
        if not sig:
            if any(vrp.mid(quotes.get(s[k])) is None for k in ("short_symbol", "long_symbol")):
                done.append({"ticker": s["ticker"], "rule": "NO_QUOTE", "status": "unchecked", "why": "no two-sided quote, stop cannot be checked"})
                if not dry:
                    metrics.log_signal(tid, "NO_QUOTE")
            continue
        code, why = sig
        if not dry:
            metrics.log_signal(tid, code)
        item = {"ticker": s["ticker"], "short": s["short_symbol"], "long": s["long_symbol"], "rule": code, "why": why}
        key = f"{s['short_symbol']}|{s['long_symbol']}"
        if dry:
            item["status"] = "dry run: would close"
            done.append(item)
            continue
        cid = f"DESK-X-{s['ticker']}-{today:%Y%m%d}-{dt.datetime.now(ET):%H%M}"
        legs = [{"symbol": s["short_symbol"], "side": "buy"}, {"symbol": s["long_symbol"], "side": "sell"}]
        res = execute.execute(legs, s["contracts"], quotes, cfg, True, cid)
        item["status"] = res["status"]
        entry = book.get(key, {})
        if res["status"] == "filled":
            debit = round(-res["net"], 2)
            item["debit"] = debit
            pnl = round((s["entry_credit"] - debit) * 100 * s["contracts"], 2)
            item["pnl_before_fees"] = pnl
            fees = round(4 * cfg["commission_per_contract"] * s["contracts"], 2)
            with open(os.path.join(STATE, "closed.jsonl"), "a") as f:
                f.write(json.dumps({"id": tid, "date": today.isoformat(), "ticker": s["ticker"], "scenario": entry.get("scenario", ""),
                                    "pnl": round(pnl - fees, 2), "rule": code, "contracts": s["contracts"]}) + "\n")
            if code == "STOP_LOSS":
                metrics.check_stop(tid, s["entry_credit"], debit, cfg)
            queue_add({"op": "update", "tab": "Positions & exits", "match": entry.get("client_order_id", ""),
                       "cells": {"O": today.isoformat(), "P": f"{code}: {why}", "Q": debit}})
            queue_rows("Orders & fills", order_row(today, cid, res.get("order_id"), f"Buy {s['short_symbol']} / Sell {s['long_symbol']}",
                                                  s["contracts"], res["ladder"][0] if res.get("ladder") else "", -res["net"], "filled",
                                                  res.get("filled_at"), f"Automatic exit {code}"))
        else:
            queue_rows("Orders & fills", order_row(today, cid, res.get("order_id", ""), f"Buy {s['short_symbol']} / Sell {s['long_symbol']}",
                                                  s["contracts"], "", "", res.get("order_status") or res.get("error") or "unfilled", "",
                                                  f"Exit {code} did not fill; retried next ping"))
        done.append(item)
    return done


# ---------------------------------------------------------------- the daily screen
def screen_all(cfg, today, equity, spreads, dry):
    """Fetch each universe ticker, screen it, pre-gate its candidates. Returns (candidates, python vetoes, metrics)."""
    cands, vetoes, metrics = [], [], {}
    risk_rows = open_risk_rows(spreads, cfg)
    for u in cfg["universe"]:
        name = u["symbol"]
        try:
            fcfg = {**cfg, "fetch_min_dte": max(1, cfg["min_dte"] - 7), "max_dte": cfg["max_dte"]}
            snap, hist, raw = alpaca.build_snapshot(name, today, fcfg)
            if not dry:
                os.makedirs(os.path.join(STATE, "raw"), exist_ok=True)
                with gzip.open(os.path.join(STATE, "raw", f"{today:%Y%m%d}_{name}.json.gz"), "wt", compresslevel=6) as f:
                    f.write(json.dumps(raw, default=str))  # dumps + level 6: 5x faster than dump at level 9
            closes = [h["close"] for h in hist]
            m, cs = vrp.screen(snap, closes, today, cfg, name)
        except Exception as e:  # a data failure is a veto, never a trade
            m, cs = {"ticker": name, "sector": u["sector"], "reasons": [f"data error: {e}"]}, []
        metrics[name] = m
        if not cs:
            vetoes.append({"ticker": name, "sector": u["sector"], "metrics": m, "reasons": m["reasons"] or ["no candidate"], "code": "SCREEN"})
        for c in cs:
            probe = {"ticker": c["ticker"], "strategy": c["strategy"], "expiration": c["expiration"], "short_strike": c["short_strike"],
                     "long_strike": c["long_strike"], "decision": "APPROVE", "confidence_score": 0, "binary_catalyst_detected": False,
                     "sector": c["sector"], "veto_reasons": [], "concise_rationale": "pre-gate"}
            ok, why, n = vrp.gate(probe, [c], risk_rows, equity, cfg, closed_trades())
            blocked, unknown = events.check(c["ticker"], c["expiration"], today, events.load(), len(risk_rows))
            if ok and blocked:
                ok, why = False, blocked
            if ok:
                cands.append({**c, "max_contracts": n, "look_up": unknown, "metrics": {k: m.get(k) for k in ("trend", "sma_fast", "sma_slow", "low20", "high20", "spot")}})
            else:
                vetoes.append({"ticker": name, "sector": u["sector"], "metrics": m, "reasons": why, "code": "GATE", "candidate": c})
    return cands, vetoes, metrics


def queue_vetoes(day, vetoes):
    for v in vetoes:
        c, m = v.get("candidate"), v["metrics"]
        queue_rows("Decisions", decision_row(day, v["ticker"], v["sector"], c["strategy"] if c else "", c["expiration"] if c else "",
                                              c["short_strike"] if c else None, c["long_strike"] if c else None, 0, "VETO", None, False,
                                              v["reasons"], "Python " + v["code"] + " veto: default is cash.",
                                              "D1 VRP gate" if v["code"] == "SCREEN" else "D4-D6 hard gate", m,
                                              c["credit_limit"] if c else None, c["max_loss_per_contract"] if c else None,
                                              c["breakeven"] if c else None, f"${c['width']:g} wide, {abs(c['short_delta']):.2f} delta" if c else ""))


# ---------------------------------------------------------------- debrief
def tbill_frac(today):
    import fund_report
    return round(fund_report.tbill_pct(today) / 100, 5)


def debrief(today, acct, day, queue=True):
    eq = float(acct["equity"])
    last = float(acct.get("last_equity") or eq)
    since = (eq / START_EQUITY - 1) * 100
    tb = tbill_frac(today) * 100
    acts = day["actions"] or ["no trade"]
    lines = [f"Fund ${eq:,.0f}: today {((eq / last - 1) * 100):+.2f}%, since start {since:+.2f}% (T-bills {tb:+.2f}%).",
             "Desk: " + "; ".join(acts) + ".",
             day.get("next") or "Next: hourly pings watch exits and the 7-DTE rule; default is cash."]
    if day.get("guardrail_note"):
        lines[2] += " " + day["guardrail_note"]
    if queue:
        queue_rows("Daily debrief", [today.isoformat(), round(eq, 2), "", "", tbill_frac(today), "", day.get("spy", ""), day.get("ant", ""),
                                     day.get("reserve", ""), "Desk: " + "; ".join(acts) + ". " + lines[2]])
    return lines


# ---------------------------------------------------------------- commands
def cmd_ping(a):
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    acct, clock = alpaca.account(), alpaca.clock()
    equity = float(acct["equity"])
    wake, notes = [], []
    if not a.dry:
        metrics._write("equity.jsonl", {"equity": equity})
    if equity <= START_EQUITY * (1 - DRAWDOWN_HALT) and not a.dry:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "HALT"), "w") as f:
            f.write(f"drawdown halt {equity:.2f} at {now.isoformat()}\n")
        wake.append("ALARM")
        notes.append(f"fund ${equity:,.0f} is 15% below ${START_EQUITY:,.0f}: all new entries halted")
    halted = os.path.exists(os.path.join(STATE, "HALT"))
    positions = alpaca.positions()
    spreads, alarms = managed_book(positions, cfg)
    if alarms:
        wake.append("ALARM")
        notes += alarms
    heat = sum(r["max_loss"] for r in open_risk_rows(spreads, cfg))
    if heat > cfg["max_heat_frac"] * equity:
        wake.append("ALARM")
        notes.append(f"portfolio heat ${heat:,.0f} is over the 10% cap ${cfg['max_heat_frac'] * equity:,.0f}")
    window, mins = in_window(clock, cfg, now)
    exits = run_exits(spreads, cfg, today, a.dry) if clock.get("is_open") else []
    if exits:
        wake.append("EXIT")
        notes += [f"{e['ticker']} {e['rule']} {e['status']}: {e['why']}" for e in exits]
    marks = []
    if clock.get("is_open"):
        try:
            alerts, marks = test_alerts(positions, cfg, today, act=not a.dry)
        except Exception as e:
            alerts = [f"TEST spreads could not be checked: {e}"]
        if alerts:
            wake.append("TEST_EXIT")
            notes += alerts
    day = day_load(today)
    for e in [x for x in exits if x["status"] != "unchecked"]:
        day["actions"].append(f"{e['ticker']} closed ({e['rule']})" if e["status"] == "filled" else f"{e['ticker']} exit {e['rule']} unfilled")
    cands = []
    if (window or a.screen_now) and not day["screened"]:
        if not a.dry:  # the weekly sleeves and the T-bill reserve run in the same window, deterministically
            for cmd in (["run_daily.py", "--sleeve", "ANT"], ["run_daily.py", "--sleeve", "SPY"], ["allocate.py"]):
                t0 = time.monotonic()
                try:
                    r = subprocess.run([sys.executable, os.path.join(HERE, cmd[0])] + cmd[1:], capture_output=True, text=True, timeout=900)
                    tag = {"ANT": "ant", "SPY": "spy"}.get(cmd[-1], "reserve")
                    day[tag] = (r.stdout.strip().splitlines() or ["no output"])[-1][:120] if r.returncode == 0 else f"error exit {r.returncode}"
                    metrics.log_session("execution-trader", " ".join(cmd), r.returncode == 0, time.monotonic() - t0, r.stderr.strip()[-160:] if r.returncode else "")
                    if r.returncode:
                        wake.append("ALARM")
                        notes.append(f"{cmd[0]} {cmd[-1]} failed: {r.stderr.strip().splitlines()[-1:]}")
                except Exception as e:
                    metrics.log_session("execution-trader", " ".join(cmd), False, time.monotonic() - t0, e)
                    wake.append("ALARM")
                    notes.append(f"{cmd[0]} error: {e}")
            positions = alpaca.positions()
            spreads, _ = managed_book(positions, cfg)
        try:
            import checks
            failed = [t for ok, t in checks.run(positions, open_risk_rows(spreads, cfg), equity, cfg, today) if not ok]
        except Exception as e:
            failed = [f"daily risk checks could not run: {e}"]
        if failed:
            wake.append("ALARM")
            notes += ["risk check FAIL, no new entries today: " + t for t in failed]
        if halted or failed:
            vetoes, seen = [{"ticker": u["symbol"], "sector": u["sector"], "metrics": {}, "reasons": ["kill switch (HALT) is on" if halted else "a daily risk check failed"], "code": "SCREEN"}
                               for u in cfg["universe"]], {}
        else:
            cands, vetoes, seen = screen_all(cfg, today, equity, spreads, a.dry)
        if not a.dry:
            queue_vetoes(today, vetoes)
            day.update(screened=True, candidates=[c["short_symbol"] for c in cands])
            jsave(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": cands, "vetoes": vetoes, "metrics": seen})
        if cands:
            wake.append("CANDIDATES")
        else:
            day["actions"].append("no trade: " + "; ".join(f"{v['ticker']} ({v['reasons'][0][:60]})" for v in vetoes[:4]))
            day["next"] = "Next: default is cash; screen again tomorrow."
        if a.dry:
            print(json.dumps({"candidates": cands, "vetoes": [{k: v[k] for k in ("ticker", "code", "reasons")} for v in vetoes],
                              "metrics": {k: {x: (round(y, 4) if isinstance(y, float) else y) for x, y in m.items() if x != "reasons"}
                                          for k, m in seen.items()}}, indent=1))
    if not a.dry:
        if window and day["screened"] and not day.get("guardrails"):
            day["guardrails"] = True
            try:
                import results
                bad = metrics.breaches(today)
                import pipeline
                bad += pipeline.check(today, [u["symbol"] for u in cfg["universe"]]) if not (halted or failed) else []
                bad += [f"{r['trade']} broke {', '.join(r['broken'])}" for r in results.rule_rows(cfg) if r["broken"]]
            except Exception as e:
                bad = [f"guardrails could not be computed: {e}"]
            if bad:
                wake.append("GUARDRAIL")
                notes += bad
                day["guardrail_note"] = f"Guardrail: {bad[0][:110]}" + (f" (+{len(bad) - 1} more)" if len(bad) > 1 else "") + "."
        if window and day["screened"] and not cands and not day["debriefed"]:
            wake.append("DEBRIEF")
        jsave(day_file(today), day)
    if wake:
        print("WAKE " + " ".join(dict.fromkeys(wake)))
        for n in notes:
            print("  - " + n)
        if "CANDIDATES" in wake:
            print("  candidates: " + json.dumps([{k: c[k] for k in ("ticker", "strategy", "expiration", "short_strike", "long_strike", "credit_limit", "max_loss_per_contract",
                                                                  "max_contracts", "short_delta", "iv_rv_spread", "breakeven", "look_up")} | {"trend": c["metrics"]["trend"]} for c in cands]))
        if "DEBRIEF" in wake:
            print("  debrief: " + " | ".join(debrief(today, acct, day, queue=not a.dry)))
            day["debriefed"] = True
            jsave(day_file(today), day)
        print("  -> follow docs/ops/desk-run.md; sheet: python3 ops/sheet.py plan")
        return True
    else:
        print(f"QUIET {now:%a %H:%M} ET; market {'open' if clock.get('is_open') else 'closed'}; {len(spreads)} desk spread(s); heat ${heat:,.0f}" + "".join("; " + m for m in marks))


def cmd_execute(a):
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    d = jload(a.decision, None)
    screen = jload(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": [], "metrics": {}})
    acct, clock = alpaca.account(), alpaca.clock()
    equity = float(acct["equity"])
    spreads, _ = managed_book(alpaca.positions(), cfg)
    window, _ = in_window(clock, cfg, now)
    ok, why, n = vrp.gate(d, screen["candidates"], open_risk_rows(spreads, cfg), equity, cfg, closed_trades())
    m = screen["metrics"].get(d.get("ticker") if isinstance(d, dict) else "", {}) if isinstance(d, dict) else {}
    c = next((c for c in screen["candidates"] if isinstance(d, dict) and c["ticker"] == d.get("ticker") and c["strategy"] == d.get("strategy")), None)
    if os.path.exists(os.path.join(STATE, "HALT")):
        ok, why = False, ["kill switch (HALT) is on"]
    if ok:      # dates are checked again: anything still unknown is a veto
        blocked, unknown = events.check(c["ticker"], c["expiration"], today, events.load(), len(open_risk_rows(spreads, cfg)))
        if blocked or unknown:
            ok, why = False, blocked + unknown
    if ok and not window and not a.dry:
        ok, why = False, ["outside the trade window (last 30 minutes before the close)"]
    lever = f"${c['width']:g} wide, {abs(c['short_delta']):.2f} delta" if c else ""
    if not ok:
        if isinstance(d, dict) and not a.dry:
            queue_rows("Decisions", decision_row(today, d.get("ticker", ""), d.get("sector", ""), d.get("strategy", ""), d.get("expiration", ""),
                                                  d.get("short_strike"), d.get("long_strike"), 0, "VETO", d.get("confidence_score"),
                                                  d.get("binary_catalyst_detected"), (d.get("veto_reasons") or []) + why,
                                                  d.get("concise_rationale", ""), "D8 veto / hard gate", m, c["credit_limit"] if c else None,
                                                  c["max_loss_per_contract"] if c else None, c["breakeven"] if c else None, lever))
            day = day_load(today)
            day["actions"].append(f"{d.get('ticker', '?')} vetoed")
            day["next"] = "Next: default is cash; screen again tomorrow."
            jsave(day_file(today), day)
        print(json.dumps({"result": "NO TRADE", "reasons": why}))
        return
    legs = [{"symbol": c["short_symbol"], "side": "sell"}, {"symbol": c["long_symbol"], "side": "buy"}]
    quotes = {c["short_symbol"]: {"bid": c["short_quote"][0], "ask": c["short_quote"][1]},
              c["long_symbol"]: {"bid": c["long_quote"][0], "ask": c["long_quote"][1]}}
    cid = f"DESK-{c['ticker']}-{today:%Y%m%d}-{c['short_strike']:g}-{n}"
    if a.dry:
        print(json.dumps({"result": "DRY RUN: would place", "client_order_id": cid, "contracts": n, "ladder": execute.price_ladder(legs, quotes, cfg, False),
                          "why": why}))
        return
    res = execute.execute(legs, n, quotes, cfg, False, cid)
    scen = f"VRP {c['iv_rv_spread'] * 100:+.1f} pts|{c['metrics']['trend']}"
    legs_txt = f"Sell {c['short_symbol']} / Buy {c['long_symbol']}"
    day = day_load(today)
    queue_rows("Decisions", decision_row(today, c["ticker"], c["sector"], c["strategy"], c["expiration"], c["short_strike"], c["long_strike"], n,
                                          "APPROVE", d["confidence_score"], False, [], d["concise_rationale"],
                                          "D1 VRP, D2 structure, D3 liquidity, D4 earned risk, D5 10% heat, D6 sector", m, c["credit_limit"],
                                          c["max_loss_per_contract"], c["breakeven"], lever))
    if res["status"] == "filled":
        credit = round(res["net"], 2)
        max_loss = round((c["width"] - credit) * 100 * n + 2 * cfg["commission_per_contract"] * n, 2)
        book = jload(os.path.join(STATE, "book.json"), {})
        book[f"{c['short_symbol']}|{c['long_symbol']}"] = {"client_order_id": cid, "date": today.isoformat(), "credit": credit, "contracts": n, "scenario": vrp.scenario_key(c)}
        jsave(os.path.join(STATE, "book.json"), book)
        held = open_risk_rows(spreads, cfg)
        metrics._write("entries.jsonl", {"trade": cid, "strategy": c["strategy"], "trend": c["metrics"].get("trend"), "iv_rv": c["iv_rv_spread"], "dte": c["dte"],
                                         "short_delta": c["short_delta"], "credit": credit, "width": c["width"], "max_loss": max_loss, "equity": equity,
                                         "cap_frac": vrp.earned_risk_frac(closed_trades(), vrp.scenario_key(c), cfg)[0],
                                         "heat_after": round(sum(s["max_loss"] for s in held) + max_loss, 2),
                                         "same_sector": sum(s.get("sector") == c["sector"] for s in held), "expiry": c["expiration"],
                                         "approved": d["decision"] == "APPROVE" and not d["binary_catalyst_detected"]})
        if d.get("strategy_id"):
            metrics.log_strategy(d["strategy_id"], d.get("strategy_name") or d["strategy_id"], cid)
        queue_rows("Orders & fills", order_row(today, cid, res["order_id"], legs_txt, n, res["ladder"][0], credit, "filled", res.get("filled_at"), "Desk entry"))
        queue_rows("Positions & exits", position_row(today, cid, c, n, credit, max_loss, scen, lever))
        day["actions"].append(f"opened {c['ticker']} {c['short_strike']:g}/{c['long_strike']:g} x{n} at {credit:.2f} credit")
        day["next"] = f"Next: auto-exit at 50% profit, 1.75x stop or 7 DTE; max loss ${max_loss:,.0f}."
    else:
        queue_rows("Orders & fills", order_row(today, cid, res.get("order_id", ""), legs_txt, n, res.get("ladder", [""])[0] if res.get("ladder") else "", "",
                                              res.get("order_status") or res.get("error") or "unfilled", "", "Desk entry did not fill; cancelled, no trade"))
        day["actions"].append(f"{c['ticker']} order unfilled, cancelled")
        day["next"] = "Next: default is cash; screen again tomorrow."
    jsave(day_file(today), day)
    print(json.dumps({"result": res["status"], "client_order_id": cid, "contracts": n, "net": res.get("net")}))


def cmd_debrief(a):
    today = dt.datetime.now(ET).date()
    day = day_load(today)
    lines = debrief(today, alpaca.account(), day)
    day["debriefed"] = True
    jsave(day_file(today), day)
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["ping", "execute", "debrief", "queue", "queue-clear"])
    ap.add_argument("decision", nargs="?")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--screen-now", action="store_true", help="screen outside the trade window (use with --dry)")
    a = ap.parse_args()
    if a.cmd in ("ping", "execute"):
        seat, t0 = {"ping": "portfolio-manager", "execute": "execution-trader"}[a.cmd], time.monotonic()
        job = a.cmd + (" dry" if a.dry else "")
        try:
            woke = cmd_ping(a) if a.cmd == "ping" else cmd_execute(a)
        except BaseException as e:
            ok = isinstance(e, SystemExit) and e.code in (None, 0)
            metrics.log_session(seat, job, ok, time.monotonic() - t0, "" if ok else f"{type(e).__name__}: {e}")
            raise
        metrics.log_session(seat, job, True, time.monotonic() - t0)
        if a.cmd == "ping":
            sys.exit(10 if woke else 0)
    elif a.cmd == "debrief":
        cmd_debrief(a)
    elif a.cmd == "queue":
        print(json.dumps(queue_read()))
    else:
        p = os.path.join(STATE, "sheet_queue.jsonl")
        if os.path.exists(p):
            os.remove(p)
        print("queue cleared")


if __name__ == "__main__":
    main()
