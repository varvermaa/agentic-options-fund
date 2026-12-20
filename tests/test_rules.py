"""Rule, execution and learner tests on a synthetic Cboe-format chain. Run: python3 -m pytest -q tests"""
import copy
import datetime as dt
import gzip
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import broker, data, pricing as px, strategy  # noqa: E402

CFG = json.load(open(os.path.join(HERE, "config.json")))
R = CFG["risk_free_rate"]


def make_raw(spot, asof, expiries, base_iv=0.85, skew=0.30, spread_frac=0.04, today=None):
    today = today or dt.date.fromisoformat(asof[:10])
    opts = []
    for e in expiries:
        T = max((e - today).days, 0) / 365
        k = 100.0
        while k <= 220:
            for right in "CP":
                iv = max(0.4, base_iv + skew * (1 - k / spot))
                p = px.bs_price(spot, k, T, R, iv, right)
                half = max(0.03, spread_frac * p / 2)
                bid, ask = max(0.0, round(p - half, 2)), round(p + half, 2)
                opts.append({"option": f"ANT{e:%y%m%d}{right}{int(k * 1000):08d}", "bid": bid, "ask": ask,
                             "iv": round(iv, 4), "delta": round(px.bs_delta(spot, k, T, R, iv, right), 4),
                             "open_interest": 100, "volume": 10})
            k += 2.5
    return {"timestamp": asof, "data": {"symbol": "ANT", "current_price": spot, "prev_day_close": spot, "options": opts}}


def make_hist(last_date, closes):
    d = dt.date.fromisoformat(last_date)
    rows = []
    for c in reversed(closes):
        while d.weekday() >= 5:
            d -= dt.timedelta(days=1)
        rows.append({"date": d.isoformat(), "close": c})
        d -= dt.timedelta(days=1)
    return {"data": list(reversed(rows))}


EXPS = [dt.date(2026, 12, 24), dt.date(2026, 12, 31), dt.date(2027, 1, 8), dt.date(2027, 1, 15)]
CLOSES = [100 * math.exp(0.02 * i + 0.01 * ((-1) ** i)) for i in range(25)]  # rising, choppy


def snap_at(spot, asof, iv=0.85, spread=0.04):
    return data.parse_chain(make_raw(spot, asof, EXPS, base_iv=iv, spread_frac=spread), "ANT")


def test_parse_and_pick_expiry():
    s = snap_at(155.07, "2026-12-21 15:25:00")
    assert s["spot"] == 155.07 and s["asof"] == "2026-12-21 15:25:00" and len(s["options"]) > 100
    assert strategy.pick_expiry(s["options"], dt.date(2026, 12, 21), CFG) == dt.date(2026, 12, 31)  # 10 days beats 3
    assert strategy.pick_expiry(s["options"], dt.date(2026, 12, 18), CFG) == dt.date(2026, 12, 24)  # 6 days


def test_deterministic_entry():
    s = snap_at(155.07, "2026-12-21 15:25:00")
    hist = data.parse_history(make_hist("2026-12-18", CLOSES))
    acct = {"equity": 1000.0, "cash": 1000.0, "open_positions": 0}
    a = strategy.decide_entry(s, hist, acct, dt.date(2026, 12, 21), CFG)
    b = strategy.decide_entry(copy.deepcopy(s), copy.deepcopy(hist), dict(acct), dt.date(2026, 12, 21), CFG)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert all(r[0].startswith("R") for r in a["reasons"])
    if a["action"] == "open":
        assert a["max_loss"] <= a["metrics"]["risk_frac"] * 1000 + 1e-6
        assert a["contracts"] >= 1


def test_illiquid_means_no_trade():
    s = snap_at(155.07, "2026-12-21 15:25:00", spread=0.9)
    hist = data.parse_history(make_hist("2026-12-18", CLOSES))
    d = strategy.decide_entry(s, hist, {"equity": 1000.0, "cash": 1000.0, "open_positions": 0}, dt.date(2026, 12, 21), CFG)
    assert d["action"] == "none" and any(r[0] == "R6" for r in d["reasons"])


def _open_put_spread(spot=155.07):
    s = snap_at(spot, "2026-12-21 15:25:00")
    puts = [o for o in s["options"] if o["expiry"] == "2026-12-31" and o["right"] == "P"]
    short = next(o for o in puts if o["strike"] == 140.0)
    long = next(o for o in puts if o["strike"] == 135.0)
    legs = [strategy._leg(short, "sell", spot, 10 / 365, R), strategy._leg(long, "buy", spot, 10 / 365, R)]
    credit = strategy.fill_price(short, "sell", CFG) - strategy.fill_price(long, "buy", CFG)
    dec = {"structure": "put_credit_spread", "expiry": "2026-12-31", "legs": legs, "contracts": 1,
           "width": 5.0, "max_loss": (5 - credit) * 100, "max_profit": credit * 100, "pop": 0.8}
    st = broker.new_state(CFG, "2026-12-21 15:40")
    pos = broker.open_position(st, dec, s, dt.date(2026, 12, 21), CFG, [["R0", "test"]])
    return st, pos, s, credit


def test_accounting_round_trip_costs_only_friction():
    st, pos, s, credit = _open_put_spread()
    assert abs(pos["entry_per_share"] - credit) < 1e-9
    done = broker.close_position(st, pos, s, dt.date(2026, 12, 21), CFG, ["R0", "test"])
    friction = sum(CFG["slippage_frac"] * (l["ask"] - l["bid"]) * 2 for l in pos["legs"]) * 100 + 4 * CFG["commission_per_contract"]
    assert abs(done["pnl"] + friction) < 0.05, (done["pnl"], friction)
    assert abs(st["cash"] - (CFG["starting_cash"] + done["pnl"])) < 0.02


def test_exits():
    st, pos, s, credit = _open_put_spread()
    up = snap_at(175.0, "2026-12-23 15:25:00")
    close, reason, _ = strategy.decide_exit(pos, up, dt.date(2026, 12, 23), CFG)
    assert close and reason[0] == "R11"
    down = snap_at(132.0, "2026-12-23 15:25:00")
    close, reason, _ = strategy.decide_exit(pos, down, dt.date(2026, 12, 23), CFG)
    assert close and reason[0] == "R10"
    flat = snap_at(155.07, "2026-12-22 15:25:00")
    close, reason, _ = strategy.decide_exit(pos, flat, dt.date(2026, 12, 22), CFG)
    assert not close and reason[0] == "R13"
    exp_day = snap_at(150.0, "2026-12-31 15:25:00")
    close, reason, _ = strategy.decide_exit(pos, exp_day, dt.date(2026, 12, 31), CFG)
    assert close and reason[0] == "R9"
    near = snap_at(142.0, "2026-12-30 15:25:00")
    close, reason, _ = strategy.decide_exit(pos, near, dt.date(2026, 12, 30), CFG)
    assert close and reason[0] in ("R10", "R12")


def test_runner_preview_then_live_then_once_per_day():
    tmp = tempfile.mkdtemp()
    def save(obj, name):
        p = os.path.join(tmp, name)
        with gzip.open(p, "wt") as f:
            json.dump(obj, f)
        return p
    hist = save(make_hist("2026-12-18", CLOSES), "h.json.gz")
    fri = save(make_raw(155.07, "2026-12-18 16:15:00", EXPS), "fri.json.gz")
    mon = save(make_raw(156.0, "2026-12-21 15:25:00", EXPS), "mon.json.gz")
    run = lambda chain, now: subprocess.run([sys.executable, os.path.join(HERE, "run_daily.py"), "--chain", chain, "--history", hist,
                                              "--now", now, "--state", os.path.join(tmp, "state"), "--out", os.path.join(tmp, "out")],
                                             capture_output=True, text=True, check=True).stdout
    out = run(fri, "2026-12-20 12:00")
    st = json.load(open(os.path.join(tmp, "state", "state.json")))
    assert "preview" in out and st["cash"] == CFG["starting_cash"] and st["daily"] == [] and st["positions"] == []
    run(mon, "2026-12-21 15:40")
    st1 = json.load(open(os.path.join(tmp, "state", "state.json")))
    assert len(st1["daily"]) == 1 and st1["last_trade_date"] == "2026-12-21"
    out2 = run(mon, "2026-12-21 16:10")
    st2 = json.load(open(os.path.join(tmp, "state", "state.json")))
    assert "already traded today" in out2 and st2["cash"] == st1["cash"] and len(st2["positions"]) == len(st1["positions"])
    for name in ["key", "daily", "trades", "position", "decision", "rules", "events", "agent"]:
        assert os.path.exists(os.path.join(tmp, "out", f"{name}.json"))


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for f in fns:
        f()
        print("ok", f.__name__)
    print(f"{len(fns)} tests passed")


# ---------------------------------------------------------------- R16 execution (Alpaca mocked)
def test_price_ladder_rounds_toward_fill():
    from antpaper import execute
    cfg = json.load(open(os.path.join(HERE, "config.json")))
    q = {"S": {"bid": 1.00, "ask": 1.20}, "B": {"bid": 0.40, "ask": 0.50}}
    legs = [{"symbol": "S", "side": "sell"}, {"symbol": "B", "side": "buy"}]
    assert execute.price_ladder(legs, q, cfg, closing=False) == [0.57, 0.53, 0.5]
    close = [{"symbol": "S", "side": "buy"}, {"symbol": "B", "side": "sell"}]
    lad = execute.price_ladder(close, q, cfg, closing=True)
    assert lad[0] == -0.73 and lad[2] == -0.8 and lad[-1] == -0.9  # debit grows to natural, then 2 ticks past


def test_execute_steps_then_fills(monkeypatch):
    from antpaper import alpaca, execute
    cfg = json.load(open(os.path.join(HERE, "config.json")))
    q = {"S": {"bid": 1.00, "ask": 1.20}, "B": {"bid": 0.40, "ask": 0.50}}
    legs = [{"symbol": "S", "side": "sell"}, {"symbol": "B", "side": "buy"}]
    sent, polls = [], {"n": 0}
    monkeypatch.setattr(alpaca, "submit_mleg", lambda lg, qty, price, cid, sd=None: sent.append(("new", price, [l["intent"] for l in lg])) or {"id": "o0"})
    monkeypatch.setattr(alpaca, "replace_price", lambda oid, price, sd=None: sent.append(("replace", price)) or {"id": f"o{len(sent)}"})

    def get_order(oid, sd=None):
        polls["n"] += 1
        if len(sent) >= 2 and polls["n"] > 15:  # fills during the second step
            return {"id": oid, "status": "filled", "filled_at": "t", "legs": [{"symbol": "S", "filled_avg_price": "1.03"}, {"symbol": "B", "filled_avg_price": "0.49"}]}
        return {"id": oid, "status": "new"}
    monkeypatch.setattr(alpaca, "get_order", get_order)
    res = execute.execute(legs, 2, q, cfg, False, "t", sleep=lambda s: None, log=lambda *a: None)
    assert res["status"] == "filled" and res["net"] == 0.54
    assert sent[0] == ("new", 0.57, ["open", "open"]) and sent[1] == ("replace", 0.53)


def test_execute_unfilled_cancels(monkeypatch):
    from antpaper import alpaca, execute
    cfg = json.load(open(os.path.join(HERE, "config.json")))
    q = {"S": {"bid": 1.00, "ask": 1.20}, "B": {"bid": 0.40, "ask": 0.50}}
    legs = [{"symbol": "S", "side": "sell"}, {"symbol": "B", "side": "buy"}]
    cancelled = []
    monkeypatch.setattr(alpaca, "submit_mleg", lambda *a, **k: {"id": "o0"})
    monkeypatch.setattr(alpaca, "replace_price", lambda oid, price, sd=None: {"id": oid + "r"})
    monkeypatch.setattr(alpaca, "get_order", lambda oid, sd=None: {"id": oid, "status": "canceled" if cancelled else "new"})
    monkeypatch.setattr(alpaca, "cancel_order", lambda oid, sd=None: cancelled.append(oid))
    res = execute.execute(legs, 1, q, cfg, False, "t", sleep=lambda s: None, log=lambda *a: None)
    assert res["status"] == "unfilled" and len(res["tries"]) == 3 and cancelled


def test_alpaca_snapshot_parsing(monkeypatch):
    import datetime as dt
    from antpaper import alpaca
    cfg = json.load(open(os.path.join(HERE, "config.json")))
    snaps = {"ANT261231P00140000": {"latestQuote": {"bp": 2.1, "ap": 2.3, "t": "2026-12-21T20:39:59.123456789Z"},
                                    "greeks": {"delta": -0.22}, "impliedVolatility": 0.8},
             "XYZ261231P00140000": {"latestQuote": {"bp": 1, "ap": 2}}}
    monkeypatch.setattr(alpaca, "option_snapshots", lambda *a, **k: snaps)
    monkeypatch.setattr(alpaca, "stock_snapshot", lambda *a, **k: {"latestTrade": {"p": 151.5, "t": "2026-12-21T20:40:00Z"}, "prevDailyBar": {"c": 150.0}})
    monkeypatch.setattr(alpaca, "daily_closes", lambda *a, **k: ([{"date": "2026-12-18", "close": 150.0}, {"date": "2026-12-21", "close": 151.0}], "sip"))
    snap, hist, raw = alpaca.build_snapshot("ANT", dt.date(2026, 12, 21), cfg)
    assert snap["asof"] == "2026-12-21 15:40" and snap["spot"] == 151.5 and len(snap["options"]) == 1
    o = snap["options"][0]
    assert (o["expiry"], o["right"], o["strike"], o["bid"], o["delta"], o["iv"]) == ("2026-12-31", "P", 140.0, 2.1, -0.22, 0.8)
    assert hist == [{"date": "2026-12-18", "close": 150.0}]  # today's partial bar dropped


def test_event_calendar_blocks_or_halves():
    s = snap_at(155.07, "2026-12-21 15:25:00")
    hist = data.parse_history(make_hist("2026-12-18", CLOSES))
    acct = {"equity": 1000.0, "cash": 1000.0, "open_positions": 0}
    blocked = strategy.decide_entry(s, hist, acct, dt.date(2026, 12, 21), {**CFG, "events": [{"date": "2026-12-28", "kind": "ANT earnings", "effect": "block"}]})
    assert blocked["action"] == "none" and "ANT earnings" in blocked["reasons"][-1][1]
    base = strategy.decide_entry(s, hist, acct, dt.date(2026, 12, 21), CFG)
    half = strategy.decide_entry(s, hist, acct, dt.date(2026, 12, 21), {**CFG, "events": [{"date": "2026-12-23", "kind": "FOMC", "effect": "half"}]})
    assert any("size halved" in r[1] for r in half["reasons"])
    assert half["metrics"].get("risk_frac", 0) <= base["metrics"].get("risk_frac", 1)
    outside = strategy.decide_entry(s, hist, acct, dt.date(2026, 12, 21), {**CFG, "events": [{"date": "2027-03-01", "kind": "ANT earnings", "effect": "block"}]})
    assert json.dumps(outside, sort_keys=True) == json.dumps(base, sort_keys=True)


def test_learner_is_deterministic_and_learns(tmp_path):
    from antpaper import learner
    cfg = {**CFG, "lever_widths": [2, 5], "lever_deltas": [0.25]}
    b0 = learner.beliefs(cfg, str(tmp_path))
    assert all(v["mean"] == 0 for v in b0.values())
    p1, d1 = learner.choose(list(b0), b0, "DUET_FIN|2026-12-21")
    p2, d2 = learner.choose(list(b0), b0, "DUET_FIN|2026-12-21")
    assert (p1, d1) == (p2, d2)  # same day, same choice
    for _ in range(6):
        learner.log_reward(str(tmp_path), "2026-12-21", "w2-d25", "live", {"pnl": 50, "max_loss": 150})
        learner.log_reward(str(tmp_path), "2026-12-21", "w5-d25", "shadow", {"pnl": -200, "max_loss": 400})
    b = learner.beliefs(cfg, str(tmp_path))
    assert b["w2-d25"]["mean"] > 0 > b["w5-d25"]["mean"] and b["w2-d25"]["sd"] < b0["w2-d25"]["sd"]
    wins = sum(learner.choose(list(b), b, f"d{i}")[0] == "w2-d25" for i in range(50))
    assert wins >= 45


def test_runner_with_learner_and_shadows(tmp_path):
    raw = make_raw(155.07, "2026-12-21 15:25:00", EXPS)
    chain = tmp_path / "c.json"; chain.write_text(json.dumps(raw))
    hist = tmp_path / "h.json"; hist.write_text(json.dumps(make_hist("2026-12-18", CLOSES)))
    st, out = tmp_path / "st", tmp_path / "out"
    cmd = [sys.executable, os.path.join(HERE, "run_daily.py"), "--chain", str(chain), "--history", str(hist),
           "--now", "2026-12-21 15:40", "--state", str(st), "--out", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    s = json.load(open(st / "state.json"))
    assert len(s["shadow_books"]) == 9 and (st / "decisions.jsonl").exists()
    d = json.loads((st / "decisions.jsonl").read_text().splitlines()[-1])
    assert len(d["arms"]) == 9 and d["mode"] == "live"


def test_scenario_beliefs_and_retirement(tmp_path):
    from antpaper import learner
    cfg = {**CFG, "lever_widths": [2, 5], "lever_deltas": [0.25]}
    for _ in range(10):  # w5 loses in sell|down, wins elsewhere
        learner.log_reward(str(tmp_path), "d", "w5-d25", "live", {"pnl": -300, "max_loss": 300, "scenario": "sell|down"})
        learner.log_reward(str(tmp_path), "d", "w5-d25", "live", {"pnl": 100, "max_loss": 300, "scenario": "sell|up"})
    down = learner.beliefs(cfg, str(tmp_path), "sell|down")
    up = learner.beliefs(cfg, str(tmp_path), "sell|up")
    assert down["w5-d25"]["status"] == "retired" and up["w5-d25"]["status"] == "preferred"
    assert down["w2-d25"]["status"] == "probation"  # no evidence yet
    pb = learner.playbook(cfg, str(tmp_path))
    assert set(pb) == {"sell|down", "sell|up"} and pb["sell|up"][0]["arm"] == "w5-d25"


def test_capability_ladder(tmp_path, monkeypatch):
    import shutil
    import importlib.util
    root = tmp_path / "fund"
    shutil.copytree(os.path.join(HERE, "ops"), root / "ops")
    shutil.copytree(os.path.join(HERE, ".claude"), root / ".claude")
    spec = importlib.util.spec_from_file_location("promote", root / "ops" / "promote.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    m.HERE = str(root)
    def review(n, scores):
        p = root / f"r{n}.json"; p.write_text(json.dumps({"sprint": n, "scores": scores})); return str(p)
    base = {"quant-researcher": {"score": 3}, "risk-manager": {"score": 3}, "event-analyst": {"score": 3},
            "code-engineer": {"score": 3}, "execution-trader": {"score": 3}, "crowd-panel": {"score": 3}}
    assert m.apply(review(1, {**base, "execution-trader": {"score": 5}})) == []        # one good sprint: not yet
    ch = m.apply(review(2, {**base, "execution-trader": {"score": 5}}))                # two in a row, above median
    assert ch == [("execution-trader", "haiku:medium", "haiku:high")]
    assert "effort: high" in (root / ".claude/agents/execution-trader.md").read_text()
    m.apply(review(3, {**base, "crowd-panel": {"score": 1}}))
    ch = m.apply(review(4, {**base, "crowd-panel": {"score": 2}, "event-analyst": {"score": 5, "cheaper_ok": True}}))
    assert ("event-analyst", "sonnet:medium", "sonnet:low") in ch
    assert all(c[0] != "crowd-panel" for c in ch)  # already at the bottom rung
