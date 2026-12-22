#!/usr/bin/env python3
"""DUET_FIN desk v2: a cheap, deterministic ping that wakes the LLM team only when a guardrail or a decision needs it.

  python3 run_desk.py ping                 # hourly in market hours; prints QUIET (exit 0) or WAKE <reasons> (exit 10)
  python3 run_desk.py ping --dry           # screen now, place nothing, write nothing (weekend check)
  python3 run_desk.py execute <decision.json> [--dry]    # JSON decision -> hard gate -> paper order
  python3 run_desk.py debrief              # the 3-line client debrief; queues the Daily debrief sheet row
  python3 run_desk.py queue | queue-clear  # rows waiting for the Google Sheet log (normal path: ops/sheet.py)
"""
import argparse
import datetime as dt
import gzip
import json
import os
import subprocess
import sys
import time
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "ops"))
from antpaper import alpaca, events, execute, vrp
from antpaper.contract import Candidate, ClosedTrade, Decision, OpenRisk, Quote, Spread
from antpaper.firm import WAKE_STEPS, WEEKLY_OPERATING_COST, costs_paid, spendable
from ops import metrics

ET = ZoneInfo("America/New_York")
STATE = os.path.join(HERE, "state", "desk")
START_EQUITY, DRAWDOWN_HALT = 100000.0, 0.15
LIVE_TEST = ("new", "accepted", "pending_new", "partially_filled", "filled")
FAST_GZIP_LEVEL = 6
CANDIDATE_KEYS_IN_WAKE: Final = ("ticker", "strategy", "expiration", "short_strike", "long_strike", "credit_limit", "max_loss_per_contract",
                                 "max_contracts", "short_delta", "iv_rv_spread", "breakeven", "look_up")
OPERATING_COST_RUN = ["allocate.py"]
COST_THEN_SLEEVE_RUNS = (OPERATING_COST_RUN, ["run_daily.py", "--sleeve", "ANT"], ["run_daily.py", "--sleeve", "SPY"])


def cfg_load() -> dict[str, Any]:
    with open(os.path.join(HERE, "desk.json")) as f:
        return json.load(f)


RULES_VERSION = "v" + cfg_load()["rules_version"]


def jload(path: str, default: Any) -> Any:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def jsave(path: str, obj: object) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=str)


def day_file(day: dt.date) -> str:
    return os.path.join(STATE, f"day_{day:%Y%m%d}.json")


def day_load(day: dt.date) -> dict[str, Any]:
    return jload(day_file(day), {"screened": False, "debriefed": False, "actions": [], "candidates": []})


def queue_add(item: dict[str, Any]) -> None:
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "sheet_queue.jsonl"), "a") as f:
        f.write(json.dumps(item) + "\n")


def queue_rows(tab: str, row: list[Any]) -> None:
    queue_add({"op": "append", "tab": tab, "row": row})


def queue_read() -> dict[str, Any]:
    p = os.path.join(STATE, "sheet_queue.jsonl")
    if not os.path.exists(p):
        return {"appends": {}, "updates": []}
    out: dict[str, Any] = {"appends": {}, "updates": []}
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


def sector_of(cfg: dict[str, Any], root: str) -> str:
    return next((u["sector"] for u in cfg["universe"] if u["symbol"] == root), root)


def in_window(clock: dict[str, Any], cfg: dict[str, Any], now: dt.datetime) -> tuple[bool, float | None]:
    if not clock.get("is_open"):
        return False, None
    mins = (dt.datetime.fromisoformat(clock["next_close"]) - now).total_seconds() / 60
    return 0 < mins <= cfg["trade_window_min"], mins


def leg_quotes(symbols: list[str]) -> dict[str, Quote]:
    out: dict[str, Quote] = {}
    for i in range(0, len(symbols), 100):
        r = alpaca.request("GET", alpaca.DATA + "/v1beta1/options/snapshots",
                           {"symbols": ",".join(symbols[i:i + 100]), "feed": "indicative"})
        for s, v in (r.get("snapshots") or {}).items():
            q = v.get("latestQuote") or {}
            out[s] = {"bid": float(q.get("bp") or 0), "ask": float(q.get("ap") or 0)}
    return out


def legacy_legs() -> dict[str, int]:
    """Signed leg quantities held by the weekly sleeves' own books (run_daily.py manages those)."""
    have: dict[str, int] = {}
    for path in ("state/state.json", "state/SPY/state.json"):
        for p in (jload(os.path.join(HERE, path), {}) or {}).get("positions") or []:
            for l in p["legs"]:
                have[l["symbol"]] = have.get(l["symbol"], 0) + (p["contracts"] if l["side"] == "buy" else -p["contracts"])
    return have


def occ_root(symbol: str) -> str:
    parsed: Any = vrp.parse_occ(symbol)
    return parsed["root"]


def other_risk(cfg: dict[str, Any]) -> list[OpenRisk]:
    """Open max loss that the desk does not manage but must count: sleeve positions and live test orders."""
    rows: list[OpenRisk] = []
    for path in ("state/state.json", "state/SPY/state.json"):
        for p in (jload(os.path.join(HERE, path), {}) or {}).get("positions") or []:
            root = occ_root(p["legs"][0]["symbol"])
            rows.append({"ticker": root, "sector": sector_of(cfg, root), "max_loss": float(p["max_loss"]), "source": "sleeve"})
    try:
        from ops import test_trade
        recs = test_trade.status()
        held = {t["client_order_id"] for t in test_trade.open_spreads(alpaca.positions(), recs)}
        for r in recs:
            if not r.get("closes") and (r["live_status"] in LIVE_TEST[:-1] or r["client_order_id"] in held):
                root = occ_root(r["legs"][0]["symbol"])
                rows.append({"ticker": root, "sector": sector_of(cfg, root), "max_loss": float(r["max_loss"]), "source": "test"})
    except Exception:
        pass
    return rows


def managed_book(positions: list[dict[str, Any]], cfg: dict[str, Any]) -> tuple[list[Spread], list[str]]:
    sub = dict(legacy_legs())
    try:
        from ops import test_trade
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


def open_risk_rows(spreads: list[Spread], cfg: dict[str, Any]) -> list[OpenRisk]:
    desk: list[OpenRisk] = [{"ticker": s["ticker"], "sector": s["sector"], "max_loss": s["max_loss"], "source": "desk"} for s in spreads]
    return desk + other_risk(cfg)


def screen_metrics_of(c: Candidate) -> Any:
    return c["metrics"]


def lever_text(c: Candidate) -> str:
    return f"${c['width']:g} wide, {abs(c['short_delta']):.2f} delta"


def decision_row(day: dt.date, ticker: str, sector: str, strategy: str, expiry: str, short_k: float | None, long_k: float | None, n: int, decision: str,
                 conf: float | None, catalyst: object, veto: list[str], why: str, rules: str, m: dict[str, Any], credit: float | None,
                 max_loss: float | None, be: float | None, lever: str) -> list[Any]:
    return [day.isoformat(), "Desk", ticker, {"BULL_PUT_SPREAD": "Put credit spread", "BEAR_CALL_SPREAD": "Call credit spread"}.get(strategy, strategy or ""),
            expiry or "", short_k if short_k is not None else "", long_k if long_k is not None else "", "", n if n else "", decision,
            round(conf / 100, 2) if conf is not None else "", bool(catalyst), sector, "; ".join(veto), why, rules,
            round(m["iv30"] / m["rv30"], 2) if m.get("iv30") and m.get("rv30") else "",
            f"VRP {m['iv_rv_spread'] * 100:+.1f} pts (30d)" if m.get("iv_rv_spread") is not None else "",
            m.get("trend", ""), round(m["iv30"], 4) if m.get("iv30") else "", round(m["rv30"], 4) if m.get("rv30") else "",
            credit if credit is not None else "", "", max_loss if max_loss is not None else "", be if be is not None else "", "", lever, RULES_VERSION, False]


def order_row(day: dt.date, client_id: str, oid: str | None, legs_txt: str, qty: int, limit: float | str, fill: float | str | None, status: str,
              filled_at: str | None, note: str) -> list[Any]:
    return [day.isoformat(), "Desk", client_id, oid, legs_txt, qty, "Multi-leg limit ladder (R16)", limit, fill if fill is not None else "", "",
            status, filled_at or "", False, note]


def position_row(day: dt.date, client_id: str, c: Candidate, n: int, credit: float, max_loss: float, scenario: str, lever: str) -> list[Any]:
    legs = f"Sell {c['short_symbol']} / Buy {c['long_symbol']}"
    return [day.isoformat(), "Desk", client_id, c["ticker"], "Put credit spread" if c["strategy"] == "BULL_PUT_SPREAD" else "Call credit spread",
            legs, c["expiration"], c["short_strike"], c["long_strike"], n, credit, max_loss, scenario, lever, "", "", "", "", "", "", False]


def closed_trades() -> list[ClosedTrade]:
    """Closed desk trades, which earn or lose sizing tiers."""
    p = os.path.join(STATE, "closed.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p) if l.strip()]


def test_alerts(positions: list[dict[str, Any]], cfg: dict[str, Any], today: dt.date, act: bool = False) -> tuple[list[str], list[str]]:
    """(alerts, marks) for the exit rules on TEST spreads; act=True also closes them through the price ladder."""
    from ops import test_trade
    tests = test_trade.open_spreads(positions)
    quotes = leg_quotes([t[k] for t in tests for k in ("short_symbol", "long_symbol")]) if tests else {}
    alerts: list[str] = []
    marks: list[str] = []
    for t in tests:
        a, b = vrp.mid(quotes.get(t["short_symbol"])), vrp.mid(quotes.get(t["long_symbol"]))
        if a is None or b is None:
            alerts.append(f"{t['client_order_id']}: no two-sided quote, stop cannot be checked")
            metrics.log_signal(t["client_order_id"], "NO_QUOTE")
        else:
            marks.append(f"test {t['ticker']} P&L ${(t['entry_credit'] - a + b) * 100 * t['contracts']:+,.0f}")
        sig = vrp.exit_signal(cast("Spread", t), quotes, today, cfg)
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


def run_exits(spreads: list[Spread], cfg: dict[str, Any], today: dt.date, dry: bool) -> list[dict[str, Any]]:
    done: list[dict[str, Any]] = []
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
        os.makedirs(STATE, exist_ok=True)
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


def save_raw_snapshot(today: dt.date, name: str, raw: dict[str, Any]) -> None:
    os.makedirs(os.path.join(STATE, "raw"), exist_ok=True)
    with gzip.open(os.path.join(STATE, "raw", f"{today:%Y%m%d}_{name}.json.gz"), "wt", compresslevel=FAST_GZIP_LEVEL) as f:
        whole_document = json.dumps(raw, default=str)
        f.write(whole_document)


def metrics_for_data_error_which_vetoes(name: str, sector: str, error: Exception) -> dict[str, Any]:
    return {"ticker": name, "sector": sector, "reasons": [f"data error: {error}"]}


def screen_all(cfg: dict[str, Any], today: dt.date, equity: float, spreads: list[Spread], capital_left: float,
               dry: bool) -> tuple[list[Candidate], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Fetch and screen each universe ticker, then pre-gate: (candidates, python vetoes, metrics by ticker)."""
    cands: list[Candidate] = []
    vetoes: list[dict[str, Any]] = []
    metrics: dict[str, dict[str, Any]] = {}
    risk_rows = open_risk_rows(spreads, cfg)
    for u in cfg["universe"]:
        name = u["symbol"]
        cs: list[Candidate]
        try:
            fcfg = {**cfg, "fetch_min_dte": max(1, cfg["min_dte"] - 7), "max_dte": cfg["max_dte"]}
            snap, hist, raw = alpaca.build_snapshot(name, today, fcfg)
            if not dry:
                save_raw_snapshot(today, name, raw)
            closes = [h["close"] for h in hist]
            m, cs = vrp.screen(snap, closes, today, cfg, name)
        except Exception as e:
            m, cs = metrics_for_data_error_which_vetoes(name, u["sector"], e), []
        metrics[name] = m
        if not cs:
            vetoes.append({"ticker": name, "sector": u["sector"], "metrics": m, "reasons": m["reasons"] or ["no candidate"], "code": "SCREEN"})
        trend_metrics = {k: m.get(k) for k in ("trend", "sma_fast", "sma_slow", "low20", "high20", "spot")}
        for candidate in cs:
            c: Candidate = {**candidate, "metrics": trend_metrics}
            probe: Decision = {"ticker": c["ticker"], "strategy": c["strategy"], "expiration": c["expiration"], "short_strike": c["short_strike"],
                     "long_strike": c["long_strike"], "decision": "APPROVE", "confidence_score": 0, "binary_catalyst_detected": False,
                     "sector": c["sector"], "veto_reasons": [], "concise_rationale": "pre-gate"}
            ok, why, n = vrp.gate(probe, [c], risk_rows, equity, cfg, closed_trades(), capital_left)
            blocked, unknown = events.check(c["ticker"], c["expiration"], today, events.load(), len(risk_rows))
            if ok and blocked:
                ok, why = False, blocked
            if ok:
                cands.append({**c, "max_contracts": n, "look_up": unknown})
            else:
                vetoes.append({"ticker": name, "sector": u["sector"], "metrics": m, "reasons": why, "code": "GATE", "candidate": c})
    return cands, vetoes, metrics


def queue_vetoes(day: dt.date, vetoes: list[dict[str, Any]]) -> None:
    for v in vetoes:
        c, m = v.get("candidate"), v["metrics"]
        queue_rows("Decisions", decision_row(day, v["ticker"], v["sector"], c["strategy"] if c else "", c["expiration"] if c else "",
                                              c["short_strike"] if c else None, c["long_strike"] if c else None, 0, "VETO", None, False,
                                              v["reasons"], "Python " + v["code"] + " veto: default is cash.",
                                              "D1 VRP gate" if v["code"] == "SCREEN" else "D4-D6 hard gate", m,
                                              c["credit_limit"] if c else None, c["max_loss_per_contract"] if c else None,
                                              c["breakeven"] if c else None, lever_text(c) if c else ""))


def tbill_frac(today: dt.date) -> float:
    from ops import fund_report
    return round(fund_report.tbill_pct(today) / 100, 5)


def debrief(today: dt.date, acct: dict[str, Any], positions: list[dict[str, Any]], day: dict[str, Any], queue: bool = True) -> list[str]:
    eq = float(acct["equity"])
    last = float(acct.get("last_equity") or eq)
    since = (eq / START_EQUITY - 1) * 100
    tb = tbill_frac(today) * 100
    acts = day["actions"] or ["no trade"]
    capital_left = spendable(eq, positions)
    weeks_left = max(0, int(capital_left // WEEKLY_OPERATING_COST))
    money = f"Spendable ${capital_left:,.0f}; T-bill costs ${costs_paid(positions):,.0f}; {weeks_left} more weekly payments."
    lines = [f"Fund ${eq:,.0f}: today {((eq / last - 1) * 100):+.2f}%, since start {since:+.2f}% (T-bills {tb:+.2f}%). {money}",
             "Desk: " + "; ".join(acts) + ".",
             day.get("next") or "Next: hourly pings watch exits and the 7-DTE rule; default is cash."]
    if day.get("guardrail_note"):
        lines[2] += " " + day["guardrail_note"]
    if queue:
        queue_rows("Daily debrief", [today.isoformat(), round(eq, 2), "", "", tbill_frac(today), "", day.get("spy", ""), day.get("ant", ""),
                                     day.get("reserve", ""), "Desk: " + "; ".join(acts) + ". " + lines[2]])
    return lines


def halt_on_drawdown(equity: float, now: dt.datetime, wake: list[str], notes: list[str]) -> None:
    if equity <= START_EQUITY * (1 - DRAWDOWN_HALT):
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "HALT"), "w") as f:
            f.write(f"drawdown halt {equity:.2f} at {now.isoformat()}\n")
        wake.append("ALARM")
        notes.append(f"fund ${equity:,.0f} is 15% below ${START_EQUITY:,.0f}: all new entries halted")


def heat_with_cap_alarm(spreads: list[Spread], cfg: dict[str, Any], equity: float, capital_left: float,
                        wake: list[str], notes: list[str]) -> float:
    heat = sum(r["max_loss"] for r in open_risk_rows(spreads, cfg))
    cap, cap_name = vrp.heat_cap(equity, capital_left, cfg)
    if heat > cap:
        wake.append("ALARM")
        notes.append(f"portfolio heat ${heat:,.0f} is over the {cap_name} ${cap:,.0f}")
    return heat


def watch_test_trades(positions: list[dict[str, Any]], cfg: dict[str, Any], today: dt.date, dry: bool, wake: list[str], notes: list[str]) -> list[str]:
    marks: list[str] = []
    try:
        alerts, marks = test_alerts(positions, cfg, today, act=not dry)
    except Exception as e:
        alerts = [f"TEST spreads could not be checked: {e}"]
    if alerts:
        wake.append("TEST_EXIT")
        notes += alerts
    return marks


def record_exit_actions(day: dict[str, Any], exits: list[dict[str, Any]]) -> None:
    for e in [x for x in exits if x["status"] != "unchecked"]:
        day["actions"].append(f"{e['ticker']} closed ({e['rule']})" if e["status"] == "filled" else f"{e['ticker']} exit {e['rule']} unfilled")


def run_cost_then_sleeves_in_trade_window(day: dict[str, Any], wake: list[str], notes: list[str]) -> bool:
    """True when this week's operating cost run succeeded."""
    cost_paid = False
    for cmd in COST_THEN_SLEEVE_RUNS:
        t0 = time.monotonic()
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, cmd[0])] + cmd[1:], capture_output=True, text=True, timeout=900)
            tag = {"ANT": "ant", "SPY": "spy"}.get(cmd[-1], "reserve")
            day[tag] = (r.stdout.strip().splitlines() or ["no output"])[-1][:120] if r.returncode == 0 else f"error exit {r.returncode}"
            cost_paid = cost_paid or (cmd == OPERATING_COST_RUN and r.returncode == 0)
            metrics.log_session("execution-trader", " ".join(cmd), r.returncode == 0, time.monotonic() - t0, r.stderr.strip()[-160:] if r.returncode else "")
            if r.returncode:
                wake.append("ALARM")
                notes.append(f"{cmd[0]} {cmd[-1]} failed: {r.stderr.strip().splitlines()[-1:]}")
        except Exception as e:
            metrics.log_session("execution-trader", " ".join(cmd), False, time.monotonic() - t0, e)
            wake.append("ALARM")
            notes.append(f"{cmd[0]} error: {e}")
    return cost_paid


def failed_risk_checks(positions: list[dict[str, Any]], spreads: list[Spread], equity: float, cfg: dict[str, Any], today: dt.date) -> list[str]:
    try:
        from ops import checks
        return [t for ok, t in checks.run(positions, open_risk_rows(spreads, cfg), equity, cfg, today) if not ok]
    except Exception as e:
        return [f"daily risk checks could not run: {e}"]


def veto_whole_universe(cfg: dict[str, Any], reason: str) -> list[dict[str, Any]]:
    return [{"ticker": u["symbol"], "sector": u["sector"], "metrics": {}, "reasons": [reason], "code": "SCREEN"} for u in cfg["universe"]]


def dry_screen_report(cands: list[Candidate], vetoes: list[dict[str, Any]], seen: dict[str, dict[str, Any]]) -> str:
    return json.dumps({"candidates": cands, "vetoes": [{k: v[k] for k in ("ticker", "code", "reasons")} for v in vetoes],
                       "metrics": {k: {x: (round(y, 4) if isinstance(y, float) else y) for x, y in m.items() if x != "reasons"}
                                   for k, m in seen.items()}}, indent=1)


def screen_for_entries(cfg: dict[str, Any], today: dt.date, equity: float, spreads: list[Spread], capital_left: float,
                       halted: bool, failed: list[str], day: dict[str, Any], dry: bool) -> list[Candidate]:
    cands: list[Candidate] = []
    seen: dict[str, dict[str, Any]] = {}
    if halted or failed:
        vetoes = veto_whole_universe(cfg, "kill switch (HALT) is on" if halted else "a daily risk check failed")
    else:
        cands, vetoes, seen = screen_all(cfg, today, equity, spreads, capital_left, dry)
    if not dry:
        queue_vetoes(today, vetoes)
        day.update(screened=True, candidates=[c["short_symbol"] for c in cands])
        jsave(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": cands, "vetoes": vetoes, "metrics": seen})
    if not cands:
        day["actions"].append("no trade: " + "; ".join(f"{v['ticker']} ({v['reasons'][0][:60]})" for v in vetoes[:4]))
        day["next"] = "Next: default is cash; screen again tomorrow."
    if dry:
        print(dry_screen_report(cands, vetoes, seen))
    return cands


def report_guardrail_breaches(day: dict[str, Any], bad: list[str], wake: list[str], notes: list[str]) -> None:
    wake.append("GUARDRAIL")
    notes += bad
    day["guardrail_note"] = f"Guardrail: {bad[0][:110]}" + (f" (+{len(bad) - 1} more)" if len(bad) > 1 else "") + "."


def print_wake_reasons(wake: list[str], notes: list[str], cands: list[Candidate]) -> None:
    print("WAKE " + " ".join(dict.fromkeys(wake)))
    for n in notes:
        print("  - " + n)
    if "CANDIDATES" in wake:
        print("  candidates: " + json.dumps([{k: c[k] for k in CANDIDATE_KEYS_IN_WAKE} | {"trend": screen_metrics_of(c)["trend"]} for c in cands]))


def cmd_ping(a: argparse.Namespace) -> bool:
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    acct, clock = alpaca.account(), alpaca.clock()
    equity = float(acct["equity"])
    wake: list[str] = []
    notes: list[str] = []
    if not a.dry:
        metrics._write("equity.jsonl", {"equity": equity})
        halt_on_drawdown(equity, now, wake, notes)
    halted = os.path.exists(os.path.join(STATE, "HALT"))
    positions = alpaca.positions()
    spreads, alarms = managed_book(positions, cfg)
    if alarms:
        wake.append("ALARM")
        notes += alarms
    window, _ = in_window(clock, cfg, now)
    exits = run_exits(spreads, cfg, today, a.dry) if clock.get("is_open") else []
    if exits:
        wake.append("EXIT")
        notes += [f"{e['ticker']} {e['rule']} {e['status']}: {e['why']}" for e in exits]
    marks = watch_test_trades(positions, cfg, today, a.dry, wake, notes) if clock.get("is_open") else []
    day = day_load(today)
    record_exit_actions(day, exits)
    cands: list[Candidate] = []
    failed: list[str] = []
    screening = (window or a.screen_now) and not day["screened"]
    already_alarmed: list[str] = []
    if screening and not a.dry:
        if not run_cost_then_sleeves_in_trade_window(day, wake, notes):
            already_alarmed = ["this week's operating cost is unpaid"]
        acct = alpaca.account()
        equity = float(acct["equity"])
        positions = alpaca.positions()
        spreads, _ = managed_book(positions, cfg)
        halted = os.path.exists(os.path.join(STATE, "HALT"))
    capital_left = spendable(equity, positions)
    heat = heat_with_cap_alarm(spreads, cfg, equity, capital_left, wake, notes)
    if screening:
        failed_checks = failed_risk_checks(positions, spreads, equity, cfg, today)
        if failed_checks:
            wake.append("ALARM")
            notes += ["risk check FAIL, no new entries today: " + t for t in failed_checks]
        failed = already_alarmed + failed_checks
        cands = screen_for_entries(cfg, today, equity, spreads, capital_left, halted, failed, day, a.dry)
        if cands:
            wake.append("CANDIDATES")
    if not a.dry:
        if window and day["screened"] and not day.get("guardrails"):
            day["guardrails"] = True
            try:
                from ops import results
                bad = metrics.breaches(today)
                from ops import pipeline
                bad += pipeline.check(today, [u["symbol"] for u in cfg["universe"]]) if not (halted or failed) else []
                bad += [f"{r['trade']} broke {', '.join(r['broken'])}" for r in results.rule_rows(cfg) if r["broken"]]
            except Exception as e:
                bad = [f"guardrails could not be computed: {e}"]
            if bad:
                report_guardrail_breaches(day, bad, wake, notes)
        if window and day["screened"] and not cands and not day["debriefed"]:
            wake.append("DEBRIEF")
        jsave(day_file(today), day)
    if not wake:
        market = "open" if clock.get("is_open") else "closed"
        print(f"QUIET {now:%a %H:%M} ET; market {market}; {len(spreads)} desk spread(s); heat ${heat:,.0f}" + "".join("; " + m for m in marks))
        return False
    print_wake_reasons(wake, notes, cands)
    if "DEBRIEF" in wake:
        print("  debrief: " + " | ".join(debrief(today, acct, positions, day, queue=not a.dry)))
        day["debriefed"] = True
        jsave(day_file(today), day)
    for reason in dict.fromkeys(wake):
        print(f"  {reason} -> {WAKE_STEPS[reason]}")
    return True


def screened_candidate(candidates: list[Candidate], d: Any) -> Candidate | None:
    return next((c for c in candidates if isinstance(d, dict) and c["ticker"] == d.get("ticker") and c["strategy"] == d.get("strategy")), None)


def event_vetoes_counting_unknown(c: Candidate, today: dt.date, spreads: list[Spread], cfg: dict[str, Any]) -> list[str]:
    blocked, unknown = events.check(c["ticker"], c["expiration"], today, events.load(), len(open_risk_rows(spreads, cfg)))
    return blocked + unknown


def record_rejected_decision(today: dt.date, d: dict[str, Any], why: list[str], m: dict[str, Any], c: Candidate | None, lever: str) -> None:
    queue_rows("Decisions", decision_row(today, d.get("ticker", ""), d.get("sector", ""), d.get("strategy", ""), d.get("expiration", ""),
                                          d.get("short_strike"), d.get("long_strike"), 0, "VETO", d.get("confidence_score"),
                                          d.get("binary_catalyst_detected"), (d.get("veto_reasons") or []) + why,
                                          d.get("concise_rationale", ""), "D8 veto / hard gate", m, c["credit_limit"] if c else None,
                                          c["max_loss_per_contract"] if c else None, c["breakeven"] if c else None, lever))
    day = day_load(today)
    day["actions"].append(f"{d.get('ticker', '?')} vetoed")
    day["next"] = "Next: default is cash; screen again tomorrow."
    jsave(day_file(today), day)


def remember_in_book(c: Candidate, cid: str, today: dt.date, credit: float, n: int) -> None:
    book = jload(os.path.join(STATE, "book.json"), {})
    book[f"{c['short_symbol']}|{c['long_symbol']}"] = {"client_order_id": cid, "date": today.isoformat(), "credit": credit, "contracts": n, "scenario": vrp.scenario_key(c)}
    jsave(os.path.join(STATE, "book.json"), book)


def log_entry_metrics(cfg: dict[str, Any], c: Candidate, d: Decision, cid: str, credit: float, max_loss: float, equity: float, spreads: list[Spread]) -> None:
    held = open_risk_rows(spreads, cfg)
    metrics._write("entries.jsonl", {"trade": cid, "strategy": c["strategy"], "trend": screen_metrics_of(c).get("trend"), "iv_rv": c["iv_rv_spread"], "dte": c["dte"],
                                     "short_delta": c["short_delta"], "credit": credit, "width": c["width"], "max_loss": max_loss, "equity": equity,
                                     "cap_frac": vrp.earned_risk_frac(closed_trades(), vrp.scenario_key(c), cfg)[0],
                                     "heat_after": round(sum(s["max_loss"] for s in held) + max_loss, 2),
                                     "same_sector": sum(s.get("sector") == c["sector"] for s in held), "expiry": c["expiration"],
                                     "approved": d["decision"] == "APPROVE" and not d["binary_catalyst_detected"]})


def record_filled_entry(cfg: dict[str, Any], today: dt.date, equity: float, spreads: list[Spread], c: Candidate, d: Decision, n: int, cid: str,
                        res: dict[str, Any], scen: str, lever: str, day: dict[str, Any]) -> None:
    credit = round(res["net"], 2)
    max_loss = round((c["width"] - credit) * 100 * n + 2 * cfg["commission_per_contract"] * n, 2)
    remember_in_book(c, cid, today, credit, n)
    log_entry_metrics(cfg, c, d, cid, credit, max_loss, equity, spreads)
    strategy_id = d.get("strategy_id")
    if strategy_id:
        metrics.log_strategy(strategy_id, d.get("strategy_name") or strategy_id, cid)
    legs_txt = f"Sell {c['short_symbol']} / Buy {c['long_symbol']}"
    queue_rows("Orders & fills", order_row(today, cid, res["order_id"], legs_txt, n, res["ladder"][0], credit, "filled", res.get("filled_at"), "Desk entry"))
    queue_rows("Positions & exits", position_row(today, cid, c, n, credit, max_loss, scen, lever))
    day["actions"].append(f"opened {c['ticker']} {c['short_strike']:g}/{c['long_strike']:g} x{n} at {credit:.2f} credit")
    day["next"] = f"Next: auto-exit at 50% profit, 1.75x stop or 7 DTE; max loss ${max_loss:,.0f}."


def record_unfilled_entry(today: dt.date, c: Candidate, n: int, cid: str, res: dict[str, Any], day: dict[str, Any]) -> None:
    legs_txt = f"Sell {c['short_symbol']} / Buy {c['long_symbol']}"
    queue_rows("Orders & fills", order_row(today, cid, res.get("order_id", ""), legs_txt, n, res.get("ladder", [""])[0] if res.get("ladder") else "", "",
                                          res.get("order_status") or res.get("error") or "unfilled", "", "Desk entry did not fill; cancelled, no trade"))
    day["actions"].append(f"{c['ticker']} order unfilled, cancelled")
    day["next"] = "Next: default is cash; screen again tomorrow."


def cmd_execute(a: argparse.Namespace) -> None:
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    d = jload(a.decision, None)
    screen = jload(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": [], "metrics": {}})
    acct, clock = alpaca.account(), alpaca.clock()
    equity = float(acct["equity"])
    positions = alpaca.positions()
    spreads, _ = managed_book(positions, cfg)
    window, _ = in_window(clock, cfg, now)
    ok, why, n = vrp.gate(d, screen["candidates"], open_risk_rows(spreads, cfg), equity, cfg, closed_trades(), spendable(equity, positions))
    m = screen["metrics"].get(d.get("ticker") if isinstance(d, dict) else "", {}) if isinstance(d, dict) else {}
    c = screened_candidate(screen["candidates"], d)
    if os.path.exists(os.path.join(STATE, "HALT")):
        ok, why = False, ["kill switch (HALT) is on"]
    if ok:
        assert c is not None
        vetoed = event_vetoes_counting_unknown(c, today, spreads, cfg)
        if vetoed:
            ok, why = False, vetoed
    if ok and not window and not a.dry:
        ok, why = False, ["outside the trade window (last 30 minutes before the close)"]
    lever = lever_text(c) if c else ""
    if not ok:
        if isinstance(d, dict) and not a.dry:
            record_rejected_decision(today, d, why, m, c, lever)
        print(json.dumps({"result": "NO TRADE", "reasons": why}))
        return
    assert c is not None
    legs = [{"symbol": c["short_symbol"], "side": "sell"}, {"symbol": c["long_symbol"], "side": "buy"}]
    quotes: dict[str, Quote] = {c["short_symbol"]: {"bid": c["short_quote"][0], "ask": c["short_quote"][1]},
                                c["long_symbol"]: {"bid": c["long_quote"][0], "ask": c["long_quote"][1]}}
    cid = f"DESK-{c['ticker']}-{today:%Y%m%d}-{c['short_strike']:g}-{n}"
    if a.dry:
        print(json.dumps({"result": "DRY RUN: would place", "client_order_id": cid, "contracts": n, "ladder": execute.price_ladder(legs, quotes, cfg, False),
                          "why": why}))
        return
    res = execute.execute(legs, n, quotes, cfg, False, cid)
    scen = f"VRP {c['iv_rv_spread'] * 100:+.1f} pts|{screen_metrics_of(c)['trend']}"
    day = day_load(today)
    queue_rows("Decisions", decision_row(today, c["ticker"], c["sector"], c["strategy"], c["expiration"], c["short_strike"], c["long_strike"], n,
                                          "APPROVE", d["confidence_score"], False, [], d["concise_rationale"],
                                          "D1 VRP, D2 structure, D3 liquidity, D4 earned risk, D5 10% heat, D6 sector", m, c["credit_limit"],
                                          c["max_loss_per_contract"], c["breakeven"], lever))
    if res["status"] == "filled":
        record_filled_entry(cfg, today, equity, spreads, c, d, n, cid, res, scen, lever, day)
    else:
        record_unfilled_entry(today, c, n, cid, res, day)
    jsave(day_file(today), day)
    print(json.dumps({"result": res["status"], "client_order_id": cid, "contracts": n, "net": res.get("net")}))


def cmd_debrief(a: argparse.Namespace) -> None:
    today = dt.datetime.now(ET).date()
    day = day_load(today)
    lines = debrief(today, alpaca.account(), alpaca.positions(), day)
    day["debriefed"] = True
    jsave(day_file(today), day)
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["ping", "execute", "debrief", "queue", "queue-clear"])
    ap.add_argument("decision", nargs="?")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--screen-now", action="store_true", help="screen outside the trade window (use with --dry)")
    a = ap.parse_args()
    if a.cmd in ("ping", "execute"):
        seat, t0 = {"ping": "portfolio-manager", "execute": "execution-trader"}[a.cmd], time.monotonic()
        job = a.cmd + (" dry" if a.dry else "")
        woke = False
        try:
            if a.cmd == "ping":
                woke = cmd_ping(a)
            else:
                cmd_execute(a)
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
