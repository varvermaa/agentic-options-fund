#!/usr/bin/env python3
"""DUET_FIN desk v2: a cheap, deterministic ping that wakes the LLM team only when a guardrail or a decision needs it.

  python3 fund.py ping                 # hourly in market hours; prints QUIET (exit 0) or WAKE <reasons> (exit 10)
  python3 fund.py ping --dry           # screen now, place nothing, write nothing (weekend check)
  python3 fund.py execute <decision.json> [--dry]    # JSON decision -> hard gate -> paper order
  python3 fund.py debrief              # the 3-line client debrief
"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final, NamedTuple, cast
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from config.firm import MAX_DAILY_LOSS_FRAC, WAKE_STEPS, costs_paid, payments_affordable, spendable
from contracts.contract import Candidate, ClosedTrade, Decision, OpenRisk, Quote, RiskReview, Spread
from contracts.validate import contract_problems
from storage import logs, unstored
from trading import alpaca, data, events, execute, freshness, misses, vrp

ET = ZoneInfo("America/New_York")
STATE = os.path.join(HERE, "state", "desk")
DECISIONS_FILE = os.path.join(HERE, "records", "decisions.jsonl")
START_EQUITY, DRAWDOWN_HALT = 100000.0, 0.15
LIVE_TEST = ("new", "accepted", "pending_new", "partially_filled", "filled")
FAST_GZIP_LEVEL = 6
AWS_CLOSE_ID = re.compile(r"AWS-X-([A-Z.]+)-([A-Z_]+)-(-?\d+)-\d{12}")
FINISHED_ORDER = ("filled", "canceled", "expired", "rejected", "replaced", "done_for_day", "calculated")
AWS_STALE_HOURS, SESSION_MINUTES_LEFT_AFTER_AN_HOUR, ALERT_CHARACTERS, ALERTS_SHOWN, ALERTS_REMEMBERED = 2, 330, 300, 10, 500
FAILED_CHECK = "could not be checked or closed: "
NO_RISK_REVIEW: Final = "no usable risk_review: ask the challenge_trade helper on AWS and copy its by, verdict and reason into risk_review"
CANDIDATE_KEYS_IN_WAKE: Final = ("ticker", "strategy", "expiration", "short_strike", "long_strike", "credit_limit", "max_loss_per_contract",
                                 "max_contracts", "short_delta", "iv_rv_spread", "breakeven", "look_up")
OPERATING_COST_RUN = ["trading/costs.py"]
COST_THEN_SLEEVE_RUNS = (OPERATING_COST_RUN, ["trading/weekly.py", "--sleeve", "ANT"], ["trading/weekly.py", "--sleeve", "SPY"])


class Outside(NamedTuple):
    """What the desk may not import, handed in by the entry point: the memory of refusals and the reports."""
    refused: Callable[[Candidate, list[str], dt.date], None]
    tbill_pct: Callable[[dt.date], float]
    guardrails: Callable[[dict[str, Any], dt.date, bool], list[str]]


def cfg_load() -> dict[str, Any]:
    with open(os.path.join(HERE, "config", "desk.json")) as f:
        return json.load(f)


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


def record_decision(day: dt.date, ticker: str, decision: str, reason: str) -> None:
    """Appends one permanent DecisionRow, once per date, ticker and decision; never raises, so no record can stop a trade or an exit."""
    try:
        row = {"date": day.isoformat(), "ticker": ticker, "decision": decision, "reason": reason or "no reason given"}
        try:
            with open(DECISIONS_FILE) as f:
                saved = f.read()
        except FileNotFoundError:
            saved = ""
        key = [f'"{name}": {json.dumps(row[name])}' for name in ("date", "ticker", "decision")]
        if not any(all(part in line for part in key) for line in saved.splitlines()):
            os.makedirs(os.path.dirname(DECISIONS_FILE), exist_ok=True)
            with open(DECISIONS_FILE, "a") as f:
                f.write(("\n" if saved and not saved.endswith("\n") else "") + json.dumps(row) + "\n")
    except Exception as e:
        print(f"decision record not written: {e}", file=sys.stderr)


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
    """Signed leg quantities held by the weekly sleeves' own books (trading/weekly.py manages those)."""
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
        from trading import test_trade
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
        from trading import test_trade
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


def closed_trades() -> list[ClosedTrade]:
    """Closed desk trades, which earn or lose sizing tiers."""
    p = os.path.join(STATE, "closed.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p) if l.strip()]


def test_alert(t: dict[str, Any], cfg: dict[str, Any], today: dt.date, act: bool, alerts: list[str], marks: list[str]) -> None:
    """Appends one TEST spread's alerts and mark, closing it when act=True and a rule fires."""
    from trading import test_trade
    quotes = leg_quotes([t["short_symbol"], t["long_symbol"]])
    mids = vrp.exit_mids(t, quotes)
    if mids is None:
        alerts.append(f"{t['client_order_id']}: no two-sided quote, stop cannot be checked")
        logs.log_signal(t["client_order_id"], "NO_QUOTE")
    else:
        marks.append(f"test {t['ticker']} P&L ${(t['entry_credit'] - mids[0] + mids[1]) * 100 * t['contracts']:+,.0f}")
    sig = vrp.exit_signal(cast("Spread", t), quotes, today, cfg)
    if not sig:
        return
    logs.log_signal(t["client_order_id"], sig[0])
    note = f"{t['client_order_id']} {sig[0]}: {sig[1]}"
    if act:
        res = test_trade.close(t["client_order_id"], cfg, quotes)
        note += f"; close {res['status']}"
        if res["status"] == "filled":
            note += f" at {-res['net']:.2f}, P&L ${res['pnl']:,.2f} after fees"
        elif res["status"] == "not sent":
            note += f": {res['error']}"
    alerts.append(note)


def test_alerts(positions: list[dict[str, Any]], cfg: dict[str, Any], today: dt.date, act: bool = False) -> tuple[list[str], list[str]]:
    """(alerts, marks) for the exit rules on TEST spreads; act=True also closes them through the price ladder."""
    from trading import test_trade
    alerts: list[str] = []
    marks: list[str] = []
    for t in test_trade.open_spreads(positions):
        try:
            test_alert(t, cfg, today, act, alerts, marks)
        except Exception as e:
            alerts.append(f"{FAILED_CHECK}{t['client_order_id']}: {str(e)[:200]}")
    return alerts, marks


def exit_spread(s: Spread, cfg: dict[str, Any], today: dt.date, dry: bool) -> dict[str, Any] | None:
    """What happened to one desk spread, or None when nothing is due."""
    quotes = leg_quotes([s["short_symbol"], s["long_symbol"]])
    sig = vrp.exit_signal(s, quotes, today, cfg)
    tid = jload(os.path.join(STATE, "book.json"), {}).get(f"{s['short_symbol']}|{s['long_symbol']}", {}).get("client_order_id") or s["short_symbol"]
    if not sig:
        if vrp.exit_mids(s, quotes) is not None:
            return None
        if not dry:
            logs.log_signal(tid, "NO_QUOTE")
        return {"ticker": s["ticker"], "rule": "NO_QUOTE", "status": "unchecked", "why": "no two-sided quote, stop cannot be checked"}
    code, why = sig
    item: dict[str, Any] = {"ticker": s["ticker"], "short": s["short_symbol"], "long": s["long_symbol"], "rule": code, "why": why}
    if dry:
        return {**item, "status": "dry run: would close"}
    logs.log_signal(tid, code)
    contracts, why_not = execute.closable(s["short_symbol"], s["long_symbol"], s["contracts"])
    if not contracts:
        return {**item, "status": "not sent", "why": why_not}
    cid = f"DESK-X-{s['ticker']}-{today:%Y%m%d}-{dt.datetime.now(ET):%H%M}"
    legs = [{"symbol": s["short_symbol"], "side": "buy"}, {"symbol": s["long_symbol"], "side": "sell"}]
    os.makedirs(STATE, exist_ok=True)
    res = execute.execute(legs, contracts, quotes, cfg, True, cid)
    item["status"] = res["status"]
    if res["status"] == "filled":
        debit = round(-res["net"], 2)
        item["debit"] = debit
        item["pnl_before_fees"] = round((s["entry_credit"] - debit) * 100 * contracts, 2)
        record_desk_close(cfg, today, s["short_symbol"], s["long_symbol"], s["ticker"], contracts, s["entry_credit"], debit, code, res.get("order_id"))
    return item


def run_exits(spreads: list[Spread], cfg: dict[str, Any], today: dt.date, dry: bool) -> list[dict[str, Any]]:
    done: list[dict[str, Any]] = []
    for s in spreads:
        try:
            item = exit_spread(s, cfg, today, dry)
        except Exception as e:
            item = {"ticker": s["ticker"], "rule": "CHECK", "status": "failed", "why": f"{s['short_symbol']} / {s['long_symbol']}: {str(e)[:200]}"}
        if item:
            done.append(item)
    return done


def record_desk_close(cfg: dict[str, Any], day: dt.date, short: str, long: str, ticker: str, contracts: int, credit: float, debit: float, code: str,
                      order_id: str | None) -> float:
    """One row in closed.jsonl for a filled desk exit; returns the profit after fees."""
    entry = jload(os.path.join(STATE, "book.json"), {}).get(f"{short}|{long}", {})
    tid = entry.get("client_order_id") or short
    pnl = round(round((credit - debit) * 100 * contracts, 2) - round(4 * cfg["commission_per_contract"] * contracts, 2), 2)
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "closed.jsonl"), "a") as f:
        f.write(json.dumps({"id": tid, "date": day.isoformat(), "ticker": ticker, "scenario": entry.get("scenario", ""),
                            "pnl": pnl, "rule": code, "contracts": contracts, "order_id": order_id}) + "\n")
    if code == "STOP_LOSS":
        misses.check_stop(tid, credit, debit, cfg)
    return pnl


def open_test_trades(short: str, long: str) -> list[dict[str, Any]]:
    """Filled TEST spreads on these two legs that no filled order has closed yet."""
    from trading import test_trade
    recs = test_trade.status()
    closed = {r["closes"] for r in recs if r.get("closes") and r["live_status"] == "filled"}
    return [{"client_order_id": r["client_order_id"], "ticker": occ_root(short), "short_symbol": short, "long_symbol": long,
             "entry_credit": r["fill_credit"], "contracts": int(r["filled_qty"])}
            for r in recs if not r.get("closes") and r["client_order_id"] not in closed and r["live_status"] == "filled"
            and {(l["symbol"], l["side"]) for l in r["legs"]} == {(short, "sell"), (long, "buy")}]


def record_aws_closes(cfg: dict[str, Any]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Records what each finished AWS closing order filled, once per order id: ((ticker, rule, note) per order, problems)."""
    from trading import test_trade
    orders = alpaca.all_orders()
    known = {o["id"]: o for o in orders}
    successors = {o["replaces"]: o for o in orders if o.get("replaces")}
    recorded = {cast("dict[str, Any]", r).get("order_id") for r in [*closed_trades(), *test_trade.records()]}
    done: list[tuple[str, str, str]] = []
    problems: list[str] = []
    for o in orders:
        try:
            filled = float(o.get("filled_qty") or 0)
            if o.get("status") not in FINISHED_ORDER or o["id"] in recorded or not filled:
                continue
            sent_by_aws = AWS_CLOSE_ID.match(execute.first_client_id(o, known))
            if not sent_by_aws:
                continue
            successor = successors.get(o["id"]) if o["status"] == "replaced" else None
            if successor and successor["status"] not in FINISHED_ORDER:
                continue
            if successor and float(successor.get("filled_qty") or 0) >= filled:
                if successor["status"] != "replaced" and successor["id"] not in recorded:
                    problems.append(f"AWS order {o['id']} was replaced after filling {filled:g}: only {successor['id']}'s fill is counted, check the number closed")
                continue
            done.append(record_aws_close(o, sent_by_aws, int(filled), cfg))
        except Exception as e:
            problems.append(f"AWS order {o['id']} could not be recorded: {e!r}"[:300])
    return done, problems


def record_aws_close(o: dict[str, Any], sent_by_aws: re.Match[str], left: int, cfg: dict[str, Any]) -> tuple[str, str, str]:
    """Books one AWS order's fill, TEST spreads first."""
    from trading import test_trade
    ticker, code, cents = sent_by_aws.groups()
    side = {l["side"]: l["symbol"] for l in o["legs"]}
    short, long = side["buy"], side["sell"]
    fills = alpaca.leg_fills(o)
    debit = round(fills[short] - fills[long], 2)
    filled_at = o.get("filled_at") or o.get("canceled_at") or o["updated_at"]
    when = dt.datetime.fromisoformat(filled_at).astimezone(ET)
    cid = sent_by_aws.group(0)
    results = []
    for t in open_test_trades(short, long):
        n = min(left, t["contracts"])
        if n:
            results.append(test_trade.record_close(t, n, cid, o["id"], debit, cfg, when))
            left -= n
    if left:
        logs.log_signal(jload(os.path.join(STATE, "book.json"), {}).get(f"{short}|{long}", {}).get("client_order_id") or short, code)
        results.append(record_desk_close(cfg, when.date(), short, long, ticker, left, int(cents) / 100, debit, code, o["id"]))
    return ticker, code, f"{ticker} {code}: AWS closed {short} / {long} at {debit:.2f}, P&L ${sum(results):,.2f} after fees"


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


def record_vetoes(day: dt.date, vetoes: list[dict[str, Any]], cands: list[Candidate]) -> None:
    passed = {c["ticker"] for c in cands}
    reasons: dict[str, list[str]] = {}
    for v in vetoes:
        if v["ticker"] not in passed:
            reasons.setdefault(v["ticker"], []).extend(v["reasons"])
    for ticker, why in reasons.items():
        record_decision(day, ticker, "VETO", "; ".join(dict.fromkeys(why)))


def tbill_frac(today: dt.date, outside: Outside) -> float:
    return round(outside.tbill_pct(today) / 100, 5)


def debrief(today: dt.date, acct: dict[str, Any], positions: list[dict[str, Any]], day: dict[str, Any], outside: Outside) -> list[str]:
    eq = vrp.payable_equity(float(acct["equity"]), positions)
    last = float(acct.get("last_equity") or eq)
    since = (eq / START_EQUITY - 1) * 100
    tb = tbill_frac(today, outside) * 100
    acts = day["actions"] or ["no trade"]
    capital_left = spendable(eq, positions)
    weeks_left = payments_affordable(capital_left, today + dt.timedelta(days=7))
    money = f"Spendable ${capital_left:,.0f}; T-bill costs ${costs_paid(positions):,.0f}; {weeks_left} more weekly payments."
    lines = [f"Fund ${eq:,.0f}: today {((eq / last - 1) * 100):+.2f}%, since start {since:+.2f}% (T-bills {tb:+.2f}%). {money}",
             "Desk: " + "; ".join(acts) + ".",
             day.get("next") or "Next: hourly pings watch exits and the 7-DTE rule; default is cash."]
    if day.get("guardrail_note"):
        lines[2] += " " + day["guardrail_note"]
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
    if any(a.startswith(FAILED_CHECK) for a in alerts):
        wake.append("ALARM")
    if alerts:
        wake.append("TEST_EXIT")
        notes += alerts
    return marks


def record_exit_actions(day: dict[str, Any], exits: list[dict[str, Any]]) -> None:
    for e in [x for x in exits if x["status"] not in ("unchecked", "not sent", "failed")]:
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
            logs.log_session("execution-trader", " ".join(cmd), r.returncode == 0, time.monotonic() - t0, r.stderr.strip()[-160:] if r.returncode else "")
            if r.returncode:
                wake.append("ALARM")
                notes.append(f"{cmd[0]} {cmd[-1]} failed: {r.stderr.strip().splitlines()[-1:]}")
        except Exception as e:
            logs.log_session("execution-trader", " ".join(cmd), False, time.monotonic() - t0, e)
            wake.append("ALARM")
            notes.append(f"{cmd[0]} error: {e}")
    return cost_paid


def failed_risk_checks(positions: list[dict[str, Any]], spreads: list[Spread], equity: float, cfg: dict[str, Any], today: dt.date) -> list[str]:
    try:
        from trading import checks
        return [t for ok, t in checks.run(positions, open_risk_rows(spreads, cfg), equity, cfg, today) if not ok]
    except Exception as e:
        return [f"daily risk checks could not run: {e}"]


def daily_loss_reason(acct: dict[str, Any], equity: float) -> str:
    last = float(acct.get("last_equity") or 0)
    if not last or equity > last * (1 - MAX_DAILY_LOSS_FRAC):
        return ""
    return f"daily loss limit: fund ${equity:,.0f} is {MAX_DAILY_LOSS_FRAC:.0%} or more below the last close ${last:,.0f}"


def veto_whole_universe(cfg: dict[str, Any], reason: str) -> list[dict[str, Any]]:
    return [{"ticker": u["symbol"], "sector": u["sector"], "metrics": {}, "reasons": [reason], "code": "SCREEN"} for u in cfg["universe"]]


def dry_screen_report(cands: list[Candidate], vetoes: list[dict[str, Any]], seen: dict[str, dict[str, Any]]) -> str:
    return json.dumps({"candidates": cands, "vetoes": [{k: v[k] for k in ("ticker", "code", "reasons")} for v in vetoes],
                       "metrics": {k: {x: (round(y, 4) if isinstance(y, float) else y) for x, y in m.items() if x != "reasons"}
                                   for k, m in seen.items()}}, indent=1)


def screen_for_entries(cfg: dict[str, Any], today: dt.date, equity: float, spreads: list[Spread], capital_left: float,
                       halted: bool, failed: list[str], day: dict[str, Any], dry: bool, outside: Outside) -> list[Candidate]:
    cands: list[Candidate] = []
    seen: dict[str, dict[str, Any]] = {}
    if halted or failed:
        vetoes = veto_whole_universe(cfg, "kill switch (HALT) is on" if halted else
                                     next((f for f in failed if f.startswith("daily loss limit")), "a daily risk check failed"))
    else:
        cands, vetoes, seen = screen_all(cfg, today, equity, spreads, capital_left, dry)
    if not dry:
        record_vetoes(today, vetoes, cands)
        day.update(screened=True, candidates=[c["short_symbol"] for c in cands])
        jsave(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": cands, "vetoes": vetoes, "metrics": seen})
        for v in vetoes:
            if "candidate" in v:
                outside.refused(v["candidate"], v["reasons"], today)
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


def one_line(text: object) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text)).split())[:ALERT_CHARACTERS]


def watch_aws(now: dt.datetime, mins_to_close: float | None, wake: list[str], notes: list[str], marks: list[str]) -> None:
    """Wakes once for each unseen AWS alert and once a day when the published data is old; an unreachable page never wakes."""
    path, today = os.path.join(STATE, "aws_seen.json"), now.date().isoformat()
    seen = jload(path, {})
    try:
        page = data.published(Path(HERE) / "cloud" / "settings.json", "data.json")
        alerts = {str(a["alert_id"]): one_line(a["text"]) for a in page.get("alerts") or []}
        age = now - dt.datetime.fromisoformat(page["updated"])
    except Exception:
        if seen.get("unreachable") != today:
            marks.append("the AWS page could not be reached")
            jsave(path, {**seen, "unreachable": today})
        return
    known = list(seen.get("alerts") or [])
    new = [key for key in alerts if key not in known]
    if new:
        wake.append("AWS_ALERT")
        notes += [f"AWS says: {alerts[key]}" for key in new[:ALERTS_SHOWN]]
    quiet = mins_to_close is not None and mins_to_close <= SESSION_MINUTES_LEFT_AFTER_AN_HOUR and age > dt.timedelta(hours=AWS_STALE_HOURS)
    if quiet and seen.get("quiet") != today:
        wake.append("AWS_QUIET")
        notes.append(f"AWS has gone quiet: its data is {age.total_seconds() / 3600:.0f} hours old")
        seen = {**seen, "quiet": today}
    jsave(path, {**seen, "alerts": [*known, *new][-ALERTS_REMEMBERED:]})


def print_wake_reasons(wake: list[str], notes: list[str], cands: list[Candidate]) -> None:
    print("WAKE " + " ".join(dict.fromkeys(wake)))
    for n in notes:
        print("  - " + n)
    if "CANDIDATES" in wake:
        print("  candidates: " + json.dumps([{k: c[k] for k in CANDIDATE_KEYS_IN_WAKE} | {"trend": screen_metrics_of(c)["trend"]} for c in cands]))


def cmd_ping(a: argparse.Namespace, outside: Outside) -> bool:
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    acct, clock = alpaca.account(), alpaca.clock()
    positions = alpaca.positions()
    equity = vrp.payable_equity(float(acct["equity"]), positions)
    wake: list[str] = []
    notes: list[str] = []
    if not a.dry:
        logs.write("equity.jsonl", {"equity": equity})
        halt_on_drawdown(equity, now, wake, notes)
    halted = os.path.exists(os.path.join(STATE, "HALT"))
    spreads, alarms = managed_book(positions, cfg)
    if alarms:
        wake.append("ALARM")
        notes += alarms
    window, mins_to_close = in_window(clock, cfg, now)
    by_aws: list[tuple[str, str, str]] = []
    if not a.dry:
        try:
            by_aws, problems = record_aws_closes(cfg)
            if problems:
                wake.append("ALARM")
                notes += problems
        except Exception as e:
            wake.append("ALARM")
            notes.append(f"closes made by AWS could not be recorded: {e}")
    if by_aws:
        wake.append("EXIT")
        notes += [note for _, _, note in by_aws]
    exits = run_exits(spreads, cfg, today, a.dry) if clock.get("is_open") else []
    if any(e["status"] == "failed" for e in exits):
        wake.append("ALARM")
    if exits:
        wake.append("EXIT")
        notes += [f"{e['ticker']} {e['rule']} {e['status']}: {e['why']}" for e in exits]
    marks = watch_test_trades(positions, cfg, today, a.dry, wake, notes) if clock.get("is_open") else []
    if not a.dry:
        watch_aws(now, mins_to_close, wake, notes, marks)
    day = day_load(today)
    day["actions"] += [f"{ticker} closed by AWS ({code})" for ticker, code, _ in by_aws]
    record_exit_actions(day, exits)
    cands: list[Candidate] = []
    failed: list[str] = []
    screening = (window or a.screen_now) and not day["screened"]
    already_alarmed: list[str] = []
    if screening and not a.dry:
        if not run_cost_then_sleeves_in_trade_window(day, wake, notes):
            already_alarmed = ["this week's operating cost is unpaid"]
        acct = alpaca.account()
        positions = alpaca.positions()
        equity = vrp.payable_equity(float(acct["equity"]), positions)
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
        loss = daily_loss_reason(acct, equity)
        if loss:
            wake.append("ALARM")
            notes.append(loss)
            failed.append(loss)
        cands = screen_for_entries(cfg, today, equity, spreads, capital_left, halted, failed, day, a.dry, outside)
        if cands:
            wake.append("CANDIDATES")
    if not a.dry:
        if window and day["screened"] and not day.get("guardrails"):
            day["guardrails"] = True
            try:
                bad = outside.guardrails(cfg, today, not (halted or failed))
            except Exception as e:
                bad = [f"guardrails could not be computed: {e}"]
            if bad:
                report_guardrail_breaches(day, bad, wake, notes)
        if window and day["screened"] and not cands and not day["debriefed"]:
            wake.append("DEBRIEF")
        jsave(day_file(today), day)
    if not a.dry and (changed := unstored.notice()):
        marks.append(changed)
    if not wake:
        market = "open" if clock.get("is_open") else "closed"
        print(f"QUIET {now:%a %H:%M} ET; market {market}; {len(spreads)} desk spread(s); heat ${heat:,.0f}" + "".join("; " + m for m in marks))
        return False
    print_wake_reasons(wake, [*notes, *[m for m in marks if "AWS" in m or "learnings" in m]], cands)
    if "DEBRIEF" in wake:
        print("  debrief: " + " | ".join(debrief(today, acct, positions, day, outside)))
        day["debriefed"] = True
        jsave(day_file(today), day)
    for reason in dict.fromkeys(wake):
        checks = "; ".join(f"python3 fund.py market news {c['ticker']}; python3 fund.py brain recall {c['ticker']}" for c in cands)
        print(f"  {reason} -> {WAKE_STEPS[reason].format(checks=checks)}")
    return True


def screened_candidate(candidates: list[Candidate], d: Any) -> Candidate | None:
    return next((c for c in candidates if isinstance(d, dict) and c["ticker"] == d.get("ticker") and c["strategy"] == d.get("strategy")), None)


def event_vetoes_counting_unknown(c: Candidate, today: dt.date, spreads: list[Spread], cfg: dict[str, Any]) -> list[str]:
    blocked, unknown = events.check(c["ticker"], c["expiration"], today, events.load(), len(open_risk_rows(spreads, cfg)))
    return blocked + unknown


def news_read_today(ticker: str, today: dt.date) -> bool:
    return any(r["ticker"] == ticker and r["time"].startswith(today.isoformat()) for r in logs.rows("news.jsonl"))


def brain_searched_today(ticker: str, today: dt.date) -> bool:
    return any(ticker in r["words"] and r["time"].startswith(today.isoformat()) for r in logs.rows("recall.jsonl"))


def given_review(d: Any) -> RiskReview | None:
    review = d.get("risk_review") if isinstance(d, dict) else None
    return None if review is None or contract_problems(review, RiskReview) else cast(RiskReview, review)


def risk_objection(d: Any) -> str | None:
    """Why an approval may not go on: no review by the risk helper, or an objection the manager has not answered."""
    review = given_review(d)
    if review is None:
        return NO_RISK_REVIEW
    if review["verdict"] == "PASS" or (review.get("manager_reply") or "").strip():
        return None
    return f"the risk helper says {review['verdict']}: {review['reason']}; answer it in risk_review.manager_reply to go on"


def review_record(d: Any) -> list[str]:
    review = given_review(d)
    if review is None:
        return []
    reply = (review.get("manager_reply") or "").strip()
    return [f"risk helper {review['by']} said {review['verdict']}: {review['reason']}", *([f"manager replied: {reply}"] if reply else [])]


def record_rejected_decision(today: dt.date, d: dict[str, Any], why: list[str]) -> None:
    if d.get("ticker"):
        record_decision(today, str(d["ticker"]), "VETO", "; ".join(str(x) for x in [*(d.get("veto_reasons") or []), *why, *review_record(d)]))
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
    logs.write("entries.jsonl", {"trade": cid, "strategy": c["strategy"], "trend": screen_metrics_of(c).get("trend"), "iv_rv": c["iv_rv_spread"], "dte": c["dte"],
                                     "short_delta": c["short_delta"], "credit": credit, "width": c["width"], "max_loss": max_loss, "equity": equity,
                                     "cap_frac": vrp.earned_risk_frac(closed_trades(), vrp.scenario_key(c), cfg)[0],
                                     "heat_after": round(sum(s["max_loss"] for s in held) + max_loss, 2),
                                     "same_sector": sum(s.get("sector") == c["sector"] for s in held), "expiry": c["expiration"],
                                     "approved": d["decision"] == "APPROVE" and not d["binary_catalyst_detected"]})


def record_filled_entry(cfg: dict[str, Any], today: dt.date, equity: float, spreads: list[Spread], c: Candidate, d: Decision, n: int, cid: str,
                        res: dict[str, Any], day: dict[str, Any]) -> None:
    credit = round(res["net"], 2)
    max_loss = round((c["width"] - credit) * 100 * n + 2 * cfg["commission_per_contract"] * n, 2)
    remember_in_book(c, cid, today, credit, n)
    log_entry_metrics(cfg, c, d, cid, credit, max_loss, equity, spreads)
    strategy_id = d.get("strategy_id")
    if strategy_id:
        logs.log_strategy(strategy_id, d.get("strategy_name") or strategy_id, cid)
    day["actions"].append(f"opened {c['ticker']} {c['short_strike']:g}/{c['long_strike']:g} x{n} at {credit:.2f} credit")
    day["next"] = f"Next: auto-exit at 50% profit, 1.75x stop or 7 DTE; max loss ${max_loss:,.0f}."


def record_unfilled_entry(c: Candidate, day: dict[str, Any]) -> None:
    day["actions"].append(f"{c['ticker']} order unfilled, cancelled")
    day["next"] = "Next: default is cash; screen again tomorrow."


def cmd_execute(a: argparse.Namespace, outside: Outside) -> None:
    cfg, now = cfg_load(), dt.datetime.now(ET)
    today = now.date()
    d = jload(a.decision, None)
    screen = jload(os.path.join(STATE, f"screen_{today:%Y%m%d}.json"), {"candidates": [], "metrics": {}})
    acct, clock = alpaca.account(), alpaca.clock()
    positions = alpaca.positions()
    equity = vrp.payable_equity(float(acct["equity"]), positions)
    spreads, _ = managed_book(positions, cfg)
    window, _ = in_window(clock, cfg, now)
    ok, why, n = vrp.gate(d, screen["candidates"], open_risk_rows(spreads, cfg), equity, cfg, closed_trades(), spendable(equity, positions))
    c = screened_candidate(screen["candidates"], d)
    if os.path.exists(os.path.join(STATE, "HALT")):
        ok, why = False, ["kill switch (HALT) is on"]
    loss = daily_loss_reason(acct, equity)
    if loss:
        ok, why = False, [loss]
    if ok:
        assert c is not None
        vetoed = event_vetoes_counting_unknown(c, today, spreads, cfg)
        if vetoed:
            ok, why = False, vetoed
    if ok and c is not None and not news_read_today(c["ticker"], today):
        ok, why = False, [f"today's news is missing: python3 fund.py market news {c['ticker']}"]
    if ok and c is not None and not brain_searched_today(c["ticker"], today):
        ok, why = False, [f"the brain was not searched today: python3 fund.py brain recall {c['ticker']}"]
    if ok and (objection := risk_objection(d)):
        ok, why = False, [objection]
    if not ok and isinstance(d, dict) and d.get("decision") == "APPROVE" and d.get("risk_review") is not None and given_review(d) is None:
        why = list(dict.fromkeys([*why, NO_RISK_REVIEW]))
    if ok and not window and not a.dry:
        ok, why = False, ["outside the trade window (last 30 minutes before the close)"]
    if ok:
        assert c is not None
        fresh, stale = freshness.recheck(c, cfg, screen["metrics"].get(c["ticker"], {}), today)
        if fresh is None:
            ok, why = False, stale
        else:
            c = fresh
            ok, why, n = vrp.gate(d, [c], open_risk_rows(spreads, cfg), equity, cfg, closed_trades(), spendable(equity, positions))
    if not ok:
        if isinstance(d, dict) and not a.dry:
            record_rejected_decision(today, d, why)
            if c:
                outside.refused(c, (d.get("veto_reasons") or []) + why, today)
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
    day = day_load(today)
    record_decision(today, c["ticker"], "APPROVE", "; ".join([d["concise_rationale"], *review_record(d)]))
    if res["status"] == "filled":
        record_filled_entry(cfg, today, equity, spreads, c, d, n, cid, res, day)
    else:
        record_unfilled_entry(c, day)
    jsave(day_file(today), day)
    print(json.dumps({"result": res["status"], "client_order_id": cid, "contracts": n, "net": res.get("net")}))


def cmd_debrief(a: argparse.Namespace, outside: Outside) -> None:
    today = dt.datetime.now(ET).date()
    day = day_load(today)
    lines = debrief(today, alpaca.account(), alpaca.positions(), day, outside)
    day["debriefed"] = True
    jsave(day_file(today), day)
    print("\n".join(lines))


def main(outside: Outside) -> None:
    ap = argparse.ArgumentParser(prog="desk.py")
    ap.add_argument("cmd", choices=["ping", "execute", "debrief"])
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
                woke = cmd_ping(a, outside)
            else:
                cmd_execute(a, outside)
        except BaseException as e:
            ok = isinstance(e, SystemExit) and e.code in (None, 0)
            logs.log_session(seat, job, ok, time.monotonic() - t0, "" if ok else f"{type(e).__name__}: {e}")
            raise
        logs.log_session(seat, job, True, time.monotonic() - t0)
        if a.cmd == "ping":
            sys.exit(10 if woke else 0)
    else:
        cmd_debrief(a, outside)
