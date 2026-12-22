#!/usr/bin/env python3
"""One daily run of a DUET_FIN option sleeve (ANT by default, SPY with --sleeve SPY): quotes, rules R1-R17, paper orders.

  python3 run_daily.py                       # live: Alpaca quotes, paper orders on Alpaca, write outputs
  python3 run_daily.py --no-orders           # same, but the ledger uses model fills (no Alpaca orders)
  python3 run_daily.py --snap S --now "2026-12-21 15:40"                # replay a saved snapshot (no orders)
  python3 run_daily.py --chain F --history H --now "2026-12-21 15:40"   # replay saved Cboe-format files
  python3 run_daily.py --restore out/agent.json                         # rebuild code + state from a bundle

Trades happen only when the quotes are from today's session (Eastern time) and only once per trading day.
Otherwise the run is a preview: it shows what the rules would do next, and changes nothing.
"""
import argparse
import copy
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    from antpaper import alpaca, broker, data, execute, learner, strategy  # noqa: E402
except ImportError:  # empty folder: only --restore can run until the bundle rebuilds the package
    alpaca = broker = data = execute = learner = strategy = None

ET = ZoneInfo("America/New_York")
SOURCE_FILES = ["config.json", "run_daily.py", "allocate.py", "pack.py", "antpaper/__init__.py", "antpaper/pricing.py",
                "antpaper/data.py", "antpaper/alpaca.py", "antpaper/execute.py", "antpaper/learner.py", "antpaper/strategy.py",
                "antpaper/broker.py", "tests/test_rules.py", "ops/promote.py", "ops/docs.py", "ops/talk.py", "ops/fund_report.py", "ops/metrics.py", "ops/results.py", "ops/checks.py", "ops/sheet.py", "ops/pipeline.py", "ops/experiment.py", "ops/experiments.json",
                "antpaper/events.py", "events.json", "ops/consistency_key.json",
                "ops/scorecard.json", "sleeves/SPY.json", "research/backtest.py", "run_desk.py", "desk.json", "antpaper/vrp.py",
                "ops/test_trade.py", "ops/dashboard_data.py", "ops/dashboard_docs.py", "ops/listener.sh"]   # code only; pack.py adds docs and state

RULES = [
    ("R1", "Risk gates", "At most {max_open_positions} position open; stop trading below ${min_equity:,.0f} equity; no new trades while the kill switch file state/HALT exists."),
    ("R2", "Expiry", "Use the expiry closest to {target_dte} days out, within {min_dte}-{max_dte} days; skip blackout dates. An event inside the trade's life (config events) blocks it (earnings) or halves its size (Fed, CPI, jobs)."),
    ("R3", "Regime", "At-the-money implied vol / {rv_window}-day realized vol: >= {sell_if_iv_over_rv} sell premium (full size), <= {buy_if_iv_under_rv} buy premium (full size), in between sell premium at half size."),
    ("R4", "Trend", "Price vs {trend_window}-day average: above +{trend_band:.0%} is up, below -{trend_band:.0%} is down, else flat."),
    ("R5", "Structure", "Selling: up -> put credit spread, down -> call credit spread, flat -> iron condor. Buying: up -> call debit spread, down -> put debit spread, flat -> no trade."),
    ("R6", "Strikes", "Short leg nearest 0.20 delta (then 0.25, 0.30 if the price check fails), wing ${width:g} further out (max ${max_width:g}). Debit spreads: long leg nearest {debit_long_delta:.2f} delta, short leg ${debit_width:g} away. Every leg must be liquid."),
    ("R7", "Price check", "Credit after slippage >= {min_credit_frac:.0%} of width ({condor_min_credit_frac:.0%} for a condor); debit <= {max_debit_frac:.0%} of width."),
    ("R8", "Size", "Contracts so the max loss (with commissions) is <= {risk_frac_full:.0%} of equity ({risk_frac_neutral:.0%} in the neutral regime) and fits in cash."),
    ("R9", "Expiry day", "Never hold into expiry: close at the expiry-day quotes. A missed expiry settles at intrinsic value."),
    ("R10", "Stop", "Credit trades: close if it costs >= {stop_loss_mult:.1f}x the credit. Debit trades: close if worth <= {debit_stop:.0%} less than paid."),
    ("R11", "Take profit", "Credit trades: close once {take_profit_frac:.0%} of the credit is kept. Debit trades: close at +{debit_take_profit:.0%}."),
    ("R12", "Last-day risk", "With <= {gamma_exit_dte} day left, close if a short strike is within {gamma_exit_buffer:.0%} of the price or in the money."),
    ("R13", "Hold", "Otherwise hold, and mark at mid prices."),
    ("R14", "Fills", "Paper fills at mid worsened by {slippage_frac:.0%} of the bid-ask spread, plus ${commission_per_contract:.2f} per contract per leg."),
    ("R15", "Cadence", "One trading decision per day; no new entry on a day a trade was closed."),
    ("R16", "Execution", "One multi-leg limit order on the Alpaca paper account, starting at the model price and stepping toward the natural price every {chase_wait_sec}s; cancel if unfilled. An unfilled entry means no trade; an unfilled exit is retried next run."),
    ("R17", "Learning", "Levers (spread width x short delta) are chosen by Thompson sampling over beliefs learned from rewards (P&L / max loss); every setting also runs a shadow book with model fills. Hard limits and R1-R16 never change."),
]


def jdump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=str)


def load_json(path, default=None):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def next_weekday(d):
    d = d + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def restore(bundle_path):
    b = load_json(bundle_path)
    for m in b["meta"]:
        if m.get("path"):
            p = os.path.join(HERE, m["path"])
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            with open(p, "w") as f:
                f.write(m["value"])
            print("restored", m["path"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chain"); ap.add_argument("--history")
    ap.add_argument("--now", help="Eastern time 'YYYY-MM-DD HH:MM' (replays and tests)")
    ap.add_argument("--sleeve", default="ANT", help="which book: ANT (config.json) or another with sleeves/<NAME>.json overrides")
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--restore")
    ap.add_argument("--snap", help="replay a saved snapshot file (state/raw/*_snap.json.gz)")
    ap.add_argument("--no-orders", action="store_true", help="never send Alpaca orders; ledger uses model fills")
    a = ap.parse_args()
    if a.restore:
        return restore(a.restore)

    cfg = load_sleeve_cfg(a.sleeve)
    default_state = os.path.join(HERE, "state") if a.sleeve == "ANT" else os.path.join(HERE, "state", a.sleeve)
    a.state = a.state or default_state
    a.out = a.out or (os.path.join(HERE, "out") if a.sleeve == "ANT" else os.path.join(HERE, "out", a.sleeve))
    os.makedirs(a.state, exist_ok=True)
    now = dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else dt.datetime.now(ET).replace(tzinfo=None)
    stamp = now.strftime("%Y%m%d-%H%M")
    state_path = os.path.join(a.state, "state.json")
    state = load_json(state_path) or broker.new_state(cfg, now.isoformat(sep=" ", timespec="minutes"))
    state["symbol_root"] = cfg.get("option_root", cfg["symbol"])

    clock = None
    if a.snap:
        saved = data.load_raw(a.snap)
        snap, hist, raw_paths = saved["snap"], saved["history"], [a.snap]
    elif a.chain:
        snap = data.parse_chain(data.load_raw(a.chain), cfg["symbol"])
        hist = data.parse_history(data.load_raw(a.history)) if a.history else []
        raw_paths = [a.chain] + ([a.history] if a.history else [])
    else:  # live source: the Alpaca paper account's market data
        clock = alpaca.clock(a.state)
        snap, hist, raw = alpaca.build_snapshot(cfg["symbol"], now.date(), cfg, a.state)
        raw_paths = [data.save_raw({"snap": snap, "history": hist}, a.state, "snap", stamp),
                     data.save_raw(raw, a.state, "alpaca", stamp)]
    use_orders = clock is not None and not a.no_orders
    if not snap["options"] or not snap["spot"] or not snap["asof"]:
        raise SystemExit("Chain has no options, price or timestamp; nothing done.")

    asof = dt.datetime.fromisoformat(snap["asof"])
    snap_date = asof.date()
    in_session = snap_date == now.date() and now.weekday() < 5 and asof.time() >= dt.time(9, 30)
    if clock is not None:  # Alpaca knows holidays and early closes; trade only near the close
        close_at = alpaca._et(clock.get("next_close")) if clock.get("next_close") else None
        mins_left = (close_at - now).total_seconds() / 60 if close_at else None
        in_session = (in_session and bool(clock.get("is_open")) and mins_left is not None
                      and 0 < mins_left <= cfg["trade_window_min"])
    already = state["last_trade_date"] == snap_date.isoformat()
    live = in_session and not already
    today = snap_date if live else next_weekday(now.date()) if not in_session else snap_date

    exits = []
    if live:
        for pos in list(state["positions"]):
            exp = dt.date.fromisoformat(pos["expiry"])
            if exp < snap_date:  # missed expiry: settle at that day's close (or today's price if unknown)
                c = next((r["close"] for r in hist if r["date"] == pos["expiry"]), snap["spot"])
                done = broker.close_position(state, pos, snap, snap_date, cfg, ["R9", f"Expired {pos['expiry']}; settled at intrinsic, price ${c:.2f}."], settle_spot=c)
                exits.append(done)
                continue
            do_close, reason, info = strategy.decide_exit(pos, snap, snap_date, cfg)
            pos["last_check"] = {"date": snap_date.isoformat(), "rule": reason, **info}
            if do_close:
                if use_orders:
                    legs_now = [{"symbol": l["symbol"], "side": "buy" if l["side"] == "sell" else "sell"} for l in pos["legs"]]
                    res = execute.execute(legs_now, pos["contracts"], quotes_of(snap), cfg, True, f"ant-{pos['id']}-close-{stamp}", a.state)
                    if res["status"] != "filled":
                        pos["exit_attempts"] = pos.get("exit_attempts", []) + [{"date": snap_date.isoformat(), "rule": reason[0], **res}]
                        state["events"].append({"date": snap_date.isoformat(), "type": "warn", "id": pos["id"],
                                                "text": f"R16: exit order for #{pos['id']} did not fill ({res.get('order_status') or res.get('error')}); holding, retry next run."})
                        continue
                    exits.append(broker.close_position(state, pos, snap, snap_date, cfg, reason, fills=res["fills"], execution=res))
                else:
                    exits.append(broker.close_position(state, pos, snap, snap_date, cfg, reason))

    for done in exits:
        if live and done.get("arm"):
            learner.log_reward(a.state, snap_date.isoformat(), done["arm"], "live", done)
    eq_now = broker.equity(state, snap)
    account = {"equity": eq_now, "cash": state["cash"], "open_positions": len(state["positions"])}
    halted = os.path.exists(os.path.join(a.state, "HALT"))
    if halted:  # kill switch: exits still run, nothing new opens
        decision = {"action": "none", "metrics": {}, "reasons": [["R1", "Kill switch: state/HALT exists, so no new trades. Delete it to resume."]]}
    elif live and exits:
        decision = {"action": "none", "metrics": {}, "reasons": [["R15", "A trade was closed today; the next entry waits for tomorrow's run."]]}
    else:
        decision = choose_arm(snap, hist, account, today, cfg, a.state)
    mode = "live" if live else ("preview: already traded today" if already else
                                ("preview: market closed or quotes not from today" if clock is None or not clock.get("is_open")
                                 else f"preview: trades only in the last {cfg['trade_window_min']} minutes before the close"))
    if live and decision["action"] == "open":
        if use_orders:
            legs_now = [{"symbol": l["symbol"], "side": l["side"]} for l in decision["legs"]]
            res = execute.execute(legs_now, decision["contracts"], quotes_of(snap), cfg, False, f"ant-{state['seq'] + 1}-open-{stamp}", a.state)
            if res["status"] == "filled":
                pos = broker.open_position(state, decision, snap, snap_date, cfg, decision["reasons"], fills=res["fills"], execution=res)
                pos["arm"], pos["scenario"] = decision.get("arm"), decision.get("scenario")
            else:
                decision["reasons"].append(["R16", f"Entry order did not fill at any step of the price ladder ({res.get('order_status') or res.get('error')}); no trade today."])
                decision["execution"] = res
                state["events"].append({"date": snap_date.isoformat(), "type": "warn", "id": None,
                                        "text": "R16: entry order did not fill; no trade today."})
                decision["action"] = "none"
        else:
            pos = broker.open_position(state, decision, snap, snap_date, cfg, decision["reasons"])
            pos["arm"], pos["scenario"] = decision.get("arm"), decision.get("scenario")

    if live:
        if state["inception"] is None:
            state["inception"] = {"date": snap_date.isoformat(), "spot": snap["spot"], "bh_shares": cfg["starting_cash"] / snap["spot"]}
        eq = broker.equity(state, snap)
        prev = state["daily"][-1]["equity"] if state["daily"] else cfg["starting_cash"]
        inc = state["inception"]
        bh = inc["bh_shares"] * snap["spot"]
        open_val = round(sum(broker.mark_position(p, snap)[0] for p in state["positions"]), 2)
        row = {"date": snap_date.isoformat(), "asof": snap["asof"], "spot": snap["spot"], "equity": eq,
               "cash": state["cash"], "open_value": open_val, "day_pnl": round(eq - prev, 2),
               "day_ret_pct": round((eq / prev - 1) * 100, 2), "cum_ret_pct": round((eq / cfg["starting_cash"] - 1) * 100, 2),
               "bh_equity": round(bh, 2), "bh_ret_pct": round((bh / cfg["starting_cash"] - 1) * 100, 2),
               "action": "; ".join([f"closed #{x['id']} ({x['close_reason'][0]})" for x in exits]
                                   + ([f"opened {decision['structure'].replace('_', ' ')}"] if decision["action"] == "open" else []))
                         or ("held" if state["positions"] else "no trade")}
        state["daily"] = [r for r in state["daily"] if r["date"] != row["date"]] + [row]
        state["last_trade_date"] = snap_date.isoformat()
    if live:
        shadow_closed = learner.run_shadows(state, snap, hist, snap_date, cfg, a.state, strategy, broker)
        learner.log_decision(a.state, {"date": snap_date.isoformat(), "asof": snap["asof"], "spot": snap["spot"],
                                       "mode": mode, "action": decision["action"], "arm": decision.get("arm"),
                                       "scenario": decision.get("scenario"),
                                       "features": {k: v for k, v in decision.get("metrics", {}).items() if not isinstance(v, (list, dict))},
                                       "arms": decision.get("arm_table"), "exits": [[x["id"], x.get("arm"), x["pnl"]] for x in exits],
                                       "shadow_closed": shadow_closed, "rules_version": cfg["rules_version"]})
    state["beliefs"] = learner.beliefs(cfg, a.state)
    jdump(learner.playbook(cfg, a.state), os.path.join(a.state, "playbook.json"))
    if clock is not None:
        state["broker_check"] = reconcile(state, a.state)
    state["last_asof"] = snap["asof"]
    state["last_run"] = {"now": now.isoformat(sep=" ", timespec="minutes"), "mode": mode, "asof": snap["asof"], "raw": raw_paths}
    jdump(state, state_path)
    write_outputs(state, snap, decision, mode, cfg, a.out)
    summary(state, snap, decision, mode, exits)


def choose_arm(snap, hist, account, today, cfg, state_dir):
    """R17: evaluate every lever setting under the full rules; Thompson-sample among the ones allowed."""
    by_arm = {a["id"]: strategy.decide_entry(snap, hist, account, today, learner.arm_cfg(cfg, a)) for a in learner.arms(cfg)}
    scen = next((learner.scenario_of(d.get("metrics")) for d in by_arm.values() if d.get("metrics", {}).get("regime")), None)
    belief = learner.beliefs(cfg, state_dir, scen)
    retired = [k for k, b in belief.items() if b.get("status") == "retired"]
    feasible = [k for k, d in by_arm.items() if d["action"] == "open" and k not in retired]
    pick, draws = learner.choose(feasible, belief, f"DUET_FIN|{today.isoformat()}")
    table = {k: {"allowed": d["action"] == "open", "draw": draws[k], "mean": belief[k]["mean"], "sd": belief[k]["sd"],
                 "credit_or_debit": d.get("entry_per_share"), "max_loss": d.get("max_loss"), "pop": d.get("pop"),
                 "why_not": None if d["action"] == "open" else d["reasons"][-1][1]} for k, d in by_arm.items()}
    if pick is None and retired and any(by_arm[k]["action"] == "open" for k in retired):
        base = by_arm[retired[0]]
        dec = copy.deepcopy(base)
        dec["action"] = "none"
        dec["reasons"].append(["R17", f"Only retired lever settings ({', '.join(retired)}) pass the rules in scenario {scen}. No trade."])
    elif pick is None:  # explain with the default lever's reasons
        base = by_arm.get(cfg.get("lever_default")) or next(iter(by_arm.values()))
        dec = copy.deepcopy(base)
        dec["reasons"].append(["R17", f"None of the {len(by_arm)} lever settings passes the rules today. No trade."])
    else:
        dec = copy.deepcopy(by_arm[pick])
        dec["arm"] = pick
        dec["scenario"] = scen
        dec["reasons"].append(["R17", f"Scenario {scen}. Levers {pick}: Thompson draw {draws[pick]:+.3f} was best of {len(feasible)} allowed settings "
                                      f"(belief {belief[pick]['mean']:+.3f} +/- {belief[pick]['sd']:.3f}, {belief[pick]['n_live']} live / {belief[pick]['n_shadow']} shadow trades)."])
    dec["arm_table"] = table
    dec["scenario"] = scen
    dec.setdefault("metrics", {})["scenario"] = scen
    return dec


def quotes_of(snap):
    return {o["symbol"]: o for o in snap["options"]}


def load_sleeve_cfg(name):
    cfg = load_json(os.path.join(HERE, "config.json"))
    if name != "ANT":
        cfg.update(load_json(os.path.join(HERE, "sleeves", f"{name}.json")))
    cfg["sleeve"] = name
    return cfg


def reconcile(state, state_dir):
    """Compare the ledger's open legs with the Alpaca paper account's option positions."""
    want = {}
    for p in state["positions"]:
        for l in p["legs"]:
            want[l["symbol"]] = want.get(l["symbol"], 0) + (p["contracts"] if l["side"] == "buy" else -p["contracts"])
    try:
        root = state.get("symbol_root") or ""
        have = {x["symbol"]: int(float(x["qty"])) for x in alpaca.positions(state_dir)
                if x.get("asset_class") == "us_option" and data.OCC.match(x["symbol"]) and data.OCC.match(x["symbol"]).group(1) == root}
        sys.path.insert(0, os.path.join(HERE, "ops"))
        import test_trade  # client-requested TEST orders share the account: take their filled legs out
        for s, q in test_trade.holdings().items():
            if s in have:
                have[s] -= q
        have = {s: q for s, q in have.items() if q}
    except Exception as e:
        return {"ok": None, "error": str(e)}
    diff = {s: {"ledger": want.get(s, 0), "alpaca": have.get(s, 0)} for s in set(want) | set(have) if want.get(s, 0) != have.get(s, 0)}
    return {"ok": not diff, "ledger": want, "alpaca": have, "diff": diff}


def write_outputs(state, snap, decision, mode, cfg, out):
    code = []
    for rel in SOURCE_FILES:
        p = os.path.join(HERE, rel)
        if os.path.exists(p):
            with open(p) as f:
                code.append({"label": rel, "path": rel, "value": f.read(), "type": "code",
                             "lang": "python" if rel.endswith(".py") else "json" if rel.endswith(".json") else "markdown"})
    src = [{"label": "Data", "value": f"{snap.get('source') or 'Saved quotes'} for {cfg['symbol']}; quotes as of {snap['asof']} ET. Paper trading only: no real-money orders."}]
    meta = code + src
    eq = broker.equity(state, snap)
    closed = state["closed"]
    wins = sum(1 for c in closed if c["won"])
    last = state["daily"][-1] if state["daily"] else None
    pos_rows, open_val = [], 0.0
    for p in state["positions"]:
        val, marks = broker.mark_position(p, snap)
        open_val += val
        mk = {m["symbol"]: m["mark"] for m in marks}
        for l in p["legs"]:
            sign = 1 if l["side"] == "buy" else -1
            pos_rows.append({"id": p["id"], "leg": f"{'Long' if sign > 0 else 'Short'} {l['strike']:g} {'call' if l['right'] == 'C' else 'put'}",
                             "symbol": l["symbol"], "expiry": p["expiry"], "contracts": p["contracts"], "entry": l["fill"],
                             "mark": mk.get(l["symbol"]), "pnl": round(sign * (mk.get(l["symbol"], 0) - l["fill"]) * 100 * p["contracts"], 2)})
    trade_rows = []
    for t in closed + state["positions"]:
        shorts = "/".join(f"{l['strike']:g}{l['right']}" for l in t["legs"])
        trade_rows.append({"id": t["id"], "status": "closed" if "closed" in t else "open", "opened": t["opened"],
                           "closed": t.get("closed"), "structure": t["structure"].replace("_", " "), "strikes": shorts,
                           "expiry": t["expiry"], "contracts": t["contracts"],
                           "entry": t["entry_per_share"], "exit": t.get("exit_per_share"),
                           "max_loss": t["max_loss"], "pop_pct": round(t["pop"] * 100, 1),
                           "pnl": t.get("pnl"), "close_rule": (t.get("close_reason") or [None])[0],
                           "close_reason": (t.get("close_reason") or [None, None])[1]})
    m = decision.get("metrics", {})
    key = [{"mode": mode, "asof": snap["asof"], "spot": snap["spot"], "equity": eq, "cash": state["cash"],
            "open_value": round(open_val, 2), "starting_cash": cfg["starting_cash"],
            "cum_ret_pct": round((eq / cfg["starting_cash"] - 1) * 100, 2),
            "day_ret_pct": last["day_ret_pct"] if last else None, "day_pnl": last["day_pnl"] if last else None,
            "bh_ret_pct": last["bh_ret_pct"] if last else None, "trading_days": len(state["daily"]),
            "trades_closed": len(closed), "wins": wins, "win_rate_pct": round(wins / len(closed) * 100, 1) if closed else None,
            "open_positions": len(state["positions"]), "rules_version": cfg["rules_version"],
            "decision": decision["action"], "decision_structure": decision.get("structure"),
            "decision_expiry": decision.get("expiry"), "decision_contracts": decision.get("contracts"),
            "decision_entry": decision.get("entry_per_share"), "decision_max_loss": decision.get("max_loss"),
            "decision_max_profit": decision.get("max_profit"),
            "decision_pop_pct": round(decision["pop"] * 100, 1) if decision.get("pop") is not None else None,
            "iv_atm_pct": round(m["iv_atm"] * 100, 1) if m.get("iv_atm") else None,
            "rv_pct": round(m["rv"] * 100, 1) if m.get("rv") else None, "iv_rv_ratio": m.get("iv_rv_ratio"),
            "regime": m.get("regime"), "trend": m.get("trend"), "trend_pct": m.get("trend_pct"),
            "inception_date": (state["inception"] or {}).get("date")}]
    decision_rows = [{"order": i + 1, "rule": r[0], "text": r[1]} for i, r in enumerate(decision["reasons"])]
    for p in state["positions"]:
        if p.get("last_check"):
            decision_rows.insert(0, {"order": 0, "rule": p["last_check"]["rule"][0], "text": f"Position #{p['id']}: " + p["last_check"]["rule"][1]})
    cfgd = dict(cfg)
    rule_rows = [{"id": rid, "rule": name, "setting": txt.format(**cfgd)} for rid, name, txt in RULES]
    files = {"key": key, "daily": state["daily"], "trades": trade_rows, "position": pos_rows,
             "decision": decision_rows, "rules": rule_rows, "events": state["events"][-50:]}
    for name, rows in files.items():
        jdump({"rows": rows, "meta": meta}, os.path.join(out, f"{name}.json"))
    bundle_meta = code + [{"label": "state/state.json", "path": "state/state.json", "value": json.dumps(state, indent=1, default=str), "type": "code", "lang": "json"}]
    jdump({"rows": [{"path": c["path"], "chars": len(c["value"])} for c in bundle_meta], "meta": bundle_meta}, os.path.join(out, "agent.json"))


def summary(state, snap, decision, mode, exits):
    eq = broker.equity(state, snap)
    print(f"[{mode}] quotes {snap['asof']} ET, {snap['symbol']} ${snap['spot']:.2f}, equity ${eq:,.2f}, cash ${state['cash']:,.2f}")
    for x in exits:
        print(f"  closed #{x['id']}: {x['close_reason'][1]} P&L ${x['pnl']:+,.2f}")
    for p in state["positions"]:
        print(f"  open #{p['id']}: {p['structure']} exp {p['expiry']} x{p['contracts']} entry {p['entry_per_share']:+.2f}/sh")
    print(f"  decision: {decision['action']} {decision.get('structure') or ''}")
    for r in decision["reasons"]:
        print(f"    {r[0]}: {r[1]}")
    if state["daily"]:
        d = state["daily"][-1]
        print(f"  day {d['day_ret_pct']:+.2f}% | since start {d['cum_ret_pct']:+.2f}% | ANT buy-and-hold {d['bh_ret_pct']:+.2f}%")


if __name__ == "__main__":
    main()
