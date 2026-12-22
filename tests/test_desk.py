"""Desk v2 tests: VRP screen, hard gate, spread pairing, automatic exits (no network)."""
import datetime as dt
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import vrp

CFG = json.load(open(os.path.join(HERE, "desk.json")))
TODAY = dt.date(2026, 12, 21)
EXP = (TODAY + dt.timedelta(days=35)).isoformat()


def chain(iv=0.30, expiry=EXP, spread=0.04):
    out = []
    for k in range(80, 101):
        mid = 0.2 * (k - 80) + 0.4
        out.append({"symbol": f"XYZ{expiry[2:4]}{expiry[5:7]}{expiry[8:10]}P{k * 1000:08d}", "expiry": expiry, "right": "P",
                    "strike": float(k), "bid": round(mid - spread / 2, 2), "ask": round(mid + spread / 2, 2), "iv": iv,
                    "delta": -(0.05 + 0.02 * (k - 80))})
    return out


def closes(step=0.1, n=60):
    return [94 + step * i for i in range(n)]


def snap(**kw):
    return {"spot": 100.0, "asof": "2026-12-21 15:40", "options": chain(**kw)}


def cfg_xyz():
    return {**CFG, "universe": CFG["universe"] + [{"symbol": "XYZ", "sector": "Test Sector", "width": 5}]}


def test_rv_and_iv_interpolation():
    flat = [100.0] * 40
    assert vrp.realized_vol(flat, 30) == 0
    assert vrp.realized_vol([100.0] * 10, 30) is None
    opts = chain(iv=0.20, expiry=(TODAY + dt.timedelta(days=21)).isoformat()) + chain(iv=0.40, expiry=(TODAY + dt.timedelta(days=42)).isoformat())
    iv = vrp.iv_30(opts, 100.0, TODAY, 30)
    assert 0.28 < iv < 0.34


FLAT = {**{k: v for k, v in CFG.items() if k != "earned_sizing"}, "risk_per_trade_frac": 0.02}


def pos(sym, qty, avg):
    return {"asset_class": "us_option", "symbol": sym, "qty": str(qty), "avg_entry_price": str(avg)}


def test_spreads_from_positions_pairs_and_alarms():
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -2, 1.50), pos("SPY270125P00395000", 2, 0.60),
                                         {"asset_class": "us_equity", "symbol": "SGOV", "qty": "249", "avg_entry_price": "100"}], CFG)
    assert al == [] and len(sp) == 1
    s = sp[0]
    assert s["contracts"] == 2 and s["width"] == 5 and s["entry_credit"] == 0.9 and s["max_loss"] == 820.0
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -1, 1.50)], CFG)
    assert sp == [] and "defined-risk" in al[0]
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -1, 1.50), pos("SPY270125P00405000", 1, 2.0)], CFG)
    assert sp == [] and "does not cover" in al[0]


def test_earned_sizing_ladder():
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "desk.json")))
    k = "BULL_PUT_SPREAD|up"
    t = lambda *p: [{"scenario": k, "pnl": x} for x in p]
    assert vrp.earned_risk_frac([], k, cfg)[0] == 0.005
    assert vrp.earned_risk_frac(t(50, 40, 60), k, cfg)[0] == 0.02
    assert vrp.earned_risk_frac(t(50, 40, -30), k, cfg)[0] == 0.005
    assert vrp.earned_risk_frac(t(*([50] * 5 + [-30])), k, cfg)[0] == 0.04
    assert vrp.earned_risk_frac(t(*([50] * 14 + [-30])), k, cfg)[0] == 0.10
    assert vrp.earned_risk_frac(t(*([50] * 12 + [-30] * 3)), k, cfg)[0] == 0.08
    assert vrp.earned_risk_frac(t(50, -80, 40, -90, 30, 20), k, cfg)[0] == 0.005
    other = [{"scenario": "BEAR_CALL_SPREAD|down", "pnl": 50}] * 20
    assert vrp.earned_risk_frac(other, k, cfg)[0] == 0.005
    assert vrp.earned_risk_frac(t(*([50] * 40)), k, cfg)[0] <= cfg["risk_per_trade_frac"]


def test_test_spreads_are_watched():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "ops"))
    from ops import test_trade
    s, l = "ANT261231P00143000", "ANT261231P00138000"
    rec = {"client_order_id": "TEST-A", "live_status": "filled", "filled_qty": 1.0, "fill_credit": 1.5,
           "legs": [{"symbol": s, "side": "sell"}, {"symbol": l, "side": "buy"}]}
    pos = [{"symbol": s, "qty": "-1"}, {"symbol": l, "qty": "1"}]
    (t,) = test_trade.open_spreads(pos, [rec])
    q = lambda a, b: {s: {"bid": a, "ask": a}, l: {"bid": b, "ask": b}}
    day = dt.date(2026, 12, 22)
    assert vrp.exit_signal(t, q(8.1, 5.65), day, CFG) is None
    assert vrp.exit_signal(t, q(9.2, 5.0), day, CFG)[0] == "STOP_LOSS"
    assert vrp.exit_signal(t, q(1.0, 0.4), day, CFG)[0] == "TAKE_PROFIT"
    assert vrp.exit_signal(t, q(8.1, 5.65), dt.date(2026, 12, 24), CFG)[0] == "DTE_EXIT"
    assert test_trade.open_spreads([], [rec]) == []
    done = {"client_order_id": "TEST-X", "closes": "TEST-A", "live_status": "filled", "legs": []}
    assert test_trade.open_spreads(pos, [rec, done]) == []


def test_firm_metrics():
    from ops import metrics as m
    ts = [{"id": "a", "strategy": "x", "pnl": 40, "orders": 2}, {"id": "b", "strategy": "x", "pnl": -100, "orders": 2},
          {"id": "c", "strategy": "y", "pnl": 20, "orders": 2}]
    s = m.score(ts)
    assert (s["total"]["wins"], s["total"]["closed"], s["total"]["revenue"], s["types_in_profit"]) == (2, 3, -40, 1)
    assert s["types"]["x"]["success_rate"] == 0.5 and s["types"]["x"]["revenue_per_order"] == -15
    links = [{"strategy_id": "S1", "name": "combo", "trade": t} for t in ("a", "b")]
    s = m.score(ts, links)
    assert (s["total"]["wins"], s["total"]["closed"], s["types"]["combo"]["wins"], s["types"]["combo"]["revenue"]) == (1, 2, 0, -60)
    s = m.score(ts, links + [{"strategy_id": "S1", "name": "combo", "trade": "z"}], ["z"])
    assert (s["total"]["closed"], s["open"][0]["open"], s["open"][0]["pnl"], s["revenue_all_trades"]) == (1, 1, -60, -40)
    assert m.link("S2", "n", ["z"], ["z"], links)[0]["trade"] == "z"
    for bad in (lambda: m.link("S2", "n", ["c"], ["z"], links), lambda: m.link("S2", "n", ["a"], ["a"], links),
                lambda: m.link("S1", "other", ["z"], ["z"], links)):
        with pytest.raises(SystemExit):
            bad()
    assert m.score([])["total"]["success_rate"] is None
    misses = [{"trade": t, "stage": g, "seat": "", "why": ""} for t, g in (("b", "event-check"), ("b", "data"), ("a", "data"), ("z", "data"))]
    r = m.miss_losses(ts, misses)
    assert (r["count"], r["dollars"], r["by_stage"]["event-check"]["count"], r["by_stage"]["data"]["count"], len(r["open"])) == (1, -100, 1, 0, 1)


def test_api_guardrail_uses_earlier_days_p95():
    from ops import metrics as m
    row = lambda d, ms, ok=True: {"time": f"2026-12-{d}T11:00:00-05:00", "kind": "stock-data", "seat": "quant-researcher", "ms": ms, "ok": ok}
    assert m.p95(list(range(1, 101))) == 95
    calls = [row(21, i) for i in range(1, 101)] + [row(22, 50)] * 17 + [row(22, 200)] * 3 + [row(22, 10, False)]
    h, limit = m.api_health(calls, dt.date(2026, 12, 22))
    assert limit == {"stock-data": 95}
    assert (h["quant-researcher"]["calls"], h["quant-researcher"]["failed"], h["quant-researcher"]["slow"]) == (21, 1, 3)
    assert m.api_health(calls[100:], dt.date(2026, 12, 22))[1] == {}


def test_missed_slots_and_stop_stage():
    from ops import metrics as m
    t = lambda h, mi: dt.datetime(2026, 12, 22, h, mi, tzinfo=m.ET)
    day, pings = dt.date(2026, 12, 22), [t(10, 36), t(12, 40)]
    assert m.missed_slots(pings, day, t(16, 0), t(14, 0), t(9, 0)) == ["11:35", "13:35"]
    assert m.missed_slots(pings, day, t(13, 0), t(16, 0), t(9, 0)) == ["11:35"]
    assert m.missed_slots(pings, day, t(16, 0), t(13, 40), t(12, 0)) == []
    assert m.stop_miss(1.5, 4.2, 1.75, [], False) is None
    assert m.stop_miss(1.5, 4.8, 1.75, [], False) == "price-gap"
    assert m.stop_miss(1.5, 4.8, 1.75, [], True) == "schedule"
    assert m.stop_miss(1.5, 4.8, 1.75, ["NO_QUOTE"], True) == "data"
    assert m.stop_miss(1.5, 4.8, 1.75, ["STOP_LOSS"], False) == "execution"


def test_return_and_drawdown():
    from ops import results as r
    d = lambda day, v, low, spy: {"date": f"2026-12-{day}", "value": v, "low": low, "spy": spy}
    p = r.performance([d(18, 100, 100, 50), d(21, 104, 101, 51), d(22, 98.8, 98.8, 50.5), d(23, 105, 103, 52)])
    assert round(p["fund"], 4) == 0.05 and round(p["spy"], 4) == 0.04 and round(p["excess"], 4) == 0.01
    assert round(p["max_drop"], 4) == -0.05 and p["drop"] == {"from": "2026-12-21", "to": "2026-12-22", "recovered": "2026-12-23"}
    assert p["drop_now"] == 0 and p["days_below_peak"] == 0
    assert r.profit_factor([{"pnl": 60}, {"pnl": -40}]) == 1.5 and r.profit_factor([{"pnl": 60}]) is None
    assert round(r.break_even_rate(CFG), 3) == 0.778


def test_rule_audit():
    from ops import results as r
    e = {"iv_rv": 0.04, "strategy": "BULL_PUT_SPREAD", "trend": "up", "dte": 36, "short_delta": -0.2, "credit": 1.0, "width": 5, "max_loss": 402,
         "equity": 100000, "cap_frac": 0.005, "heat_after": 800, "same_sector": 0, "expiry": "2027-01-29", "approved": True}
    day = dt.date(2026, 12, 24)
    assert r.audit(e, CFG, day) == []
    assert r.audit({**e, "trend": "mixed", "short_delta": -0.3, "max_loss": 900, "same_sector": 1}, CFG, day) == ["D2", "D3", "D4", "D6"]
    assert r.audit(e, CFG, dt.date(2027, 1, 25)) == ["D7"] and r.audit({**e, "closed": "2027-01-10"}, CFG, dt.date(2027, 1, 25)) == []


def test_consistency_and_cost():
    from ops import results as r
    a = [{"date": "d2", "seat": "s", "case": c, "ok": ok} for c, ok in (("A", True), ("A", True), ("B", True), ("B", False))]
    assert r.consistency(a + [{"date": "d1", "seat": "s", "case": "C", "ok": False}])["s"] == {"date": "d2", "cases": 2, "passed": 1}
    use = {"input_tokens": 1000000, "output_tokens": 100000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    assert round(r.message_cost("claude-opus-5-6", use), 6) == 6.0 and r.message_cost("<synthetic>", use) == 0
    user = lambda t, c: {"type": "user", "timestamp": f"2026-12-22T{t}:00Z", "message": {"content": c}}
    msg = lambda t, i: {"type": "assistant", "timestamp": f"2026-12-22T{t}:00Z", "message": {"id": i, "model": "claude-opus-5-6", "usage": use}}
    log = [user("15:00", "hello"), msg("15:01", "a"), msg("15:01", "a"), user("16:00", "notice"),
           user("16:01", [{"type": "tool_result", "content": r.PING_TEXT}]), msg("16:02", "b")]
    c = r.costs(log, [])["2026-12-22"]
    assert (round(c["all"], 6), round(c["desk"], 6)) == (12.0, 6.0)


def test_sheet_updates_only_changed_rows():
    from ops import results as r
    old = {"T": [["a", 1], ["b", 2], ["c", 3]]}
    assert r.changed({"T": [["a", 1], ["b", 5], ["c", 3], ["d", 4]]}, old) == [{"range": "'T'!A3:B3", "values": [["b", 5]]}, {"range": "'T'!A5:B5", "values": [["d", 4]]}]
    assert r.changed({"T": [["a", 1]]}, old) == [{"range": "'T'!A3:B4", "values": [["", ""], ["", ""]]}]
    assert r.changed(old, old) == []


CAL = {"macro_days": 2, "max_age_days": 14, "no_earnings": ["FUND"], "earnings": {}, "events": [{"ticker": "MACRO", "date": "2027-01-13", "kind": "CPI"}]}


def test_event_cases():
    from antpaper import events
    earn = lambda d, ok=True, seen="2026-12-20": {**CAL, "earnings": {"XYZ": {"date": d, "confirmed": ok, "checked": seen}}}
    chk = lambda t, cal, day=TODAY, n=0: tuple(bool(x) for x in events.check(t, "2027-01-28", day, cal, n))
    assert chk("XYZ", earn("2027-01-02")) == (True, False)
    assert chk("FUND", CAL) == (False, False)
    assert chk("FUND", {**CAL, "events": []}) == (False, True)
    assert chk("XYZ", CAL) == (False, True) and chk("XYZ", earn("2027-02-10")) == (False, False)
    assert chk("XYZ", earn("2027-02-10", ok=False)) == (False, True)
    assert chk("XYZ", earn("2027-02-10", seen="2026-12-01")) == (False, True)
    near = dt.date(2027, 1, 12)
    assert chk("FUND", CAL, near, 1) == (True, False) and chk("FUND", CAL, near, 0) == (False, False)


def test_structure_cases():
    m, c = vrp.screen(snap(), closes(), TODAY, cfg_xyz(), "XYZ")
    assert len(c) == 1
    assert vrp.screen({**snap(), "spot": 98.0}, closes(), TODAY, cfg_xyz(), "XYZ")[1] == []
    assert vrp.screen(snap(), closes(), TODAY, {**cfg_xyz(), "min_credit_frac": 0.5}, "XYZ")[1] == []
    low = closes()[:-5] + [86.0] + closes()[-4:]
    assert all(x["short_strike"] <= 86 for x in vrp.screen(snap(), low, TODAY, {**cfg_xyz(), "min_iv_rv_spread": -9}, "XYZ")[1])


def test_sheet_plan_uses_row_numbers_and_skips_auto_columns():
    from ops import sheet
    items = [{"op": "append", "tab": "Daily debrief", "row": ["2026-12-22", 99800, "", "", 0.001, "", "a"]},
             {"op": "append", "tab": "Positions & exits", "row": ["2026-12-22", "Desk", "T1"] + [""] * 18},
             {"op": "update", "tab": "Positions & exits", "match": "T1", "cells": {"O": "2027-01-05"}},
             {"op": "update", "tab": "Positions & exits", "match": "T9", "cells": {"O": "x"}}]
    out, c = sheet.plan_queue(items, {"next": {"Daily debrief": 3, "Positions & exits": 3}, "pos": {}})
    assert out[0] == {"range": "'Daily debrief'!A3:G3", "values": [["2026-12-22", 99800, None, None, 0.001, None, "a"]]}
    assert out[1]["values"][0][17:20] == [None] * 3 and out[2] == {"range": "'Positions & exits'!O3", "values": [["2027-01-05"]]}
    assert "error" in out[3] and c["next"]["Daily debrief"] == 4 and c["pos"] == {"T1": 3}


def test_experiment_bar():
    from ops import experiment as x
    day = lambda i: str(dt.date(2027, 1, 1) + dt.timedelta(days=i))
    base = [{"day": day(i), "pnl": 10 + i % 3} for i in range(30)]
    good, few = [{**t, "pnl": t["pnl"] + 50} for t in base], base[:5]
    assert x.verdict(base, good, 1).startswith("adopt") and x.verdict(base, few, 1).startswith("not enough")
    assert x.verdict(base, [{**t, "pnl": t["pnl"] + (0.3 if i % 2 else 0.1)} for i, t in enumerate(base)], 50).startswith("reject")
    for bad in ({"max_heat_frac": .2}, {"short_delta_max": .4}):
        with pytest.raises(SystemExit):
            x.register([], "a", "success rate", bad, "why", day(0))
    assert x.register([], "a", "success rate", {"short_delta_target": .17}, "why", day(0))[0]["results"] == []


def test_data_quality():
    from ops import pipeline
    q = lambda b: {"latestQuote": {"bp": b, "ap": 1.0}}
    good = {"option_snapshots": {"a": q(.9), "b": q(.8)}, "bars": [{"date": "2026-12-18", "close": 1}]}
    assert pipeline.quality("X", TODAY, good) == []
    assert len(pipeline.quality("X", TODAY, {"option_snapshots": {"a": q(0), "b": q(0)}, "bars": []})) == 2


def test_risk_check_flags_a_spread_still_open_on_exit_day(monkeypatch):
    from ops import checks
    spread = {"ticker": "ZZZ", "expiry": (TODAY + dt.timedelta(days=7)).isoformat()}
    monkeypatch.setattr(checks.vrp, "spreads_from_positions", lambda *a: ([spread], []))
    monkeypatch.setattr(checks.alpaca, "_request", lambda *a: (_ for _ in ()).throw(ValueError("refused: paper only")))
    got = checks.run([], [], 100000, {"max_heat_frac": .1, "exit_dte": 7}, TODAY)
    assert (False, "still open at 7 days or less to expiry: ['ZZZ']") in got
    assert any("ZZZ earnings date is not confirmed" in text and ok for ok, text in got)


def test_neighbouring_sheet_rows_become_one_write():
    from ops import sheet
    row = lambda tab, r: {"range": f"'{tab}'!A{r}:C{r}", "values": [[r]]}
    merged = sheet.merge_neighbours([row("Decisions", 5), row("Decisions", 6), row("Decisions", 8), row("Fund log", 9), {"range": "'Positions'!O3", "values": [[1]]}])
    assert [m["range"] for m in merged] == ["'Decisions'!A5:C6", "'Decisions'!A8:C8", "'Fund log'!A9:C9", "'Positions'!O3"]
    assert merged[0]["values"] == [[5], [6]]
