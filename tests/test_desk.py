"""Desk v2 tests: VRP screen, hard gate, spread pairing, automatic exits (no network)."""
import pytest
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import vrp  # noqa: E402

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
    assert 0.28 < iv < 0.34   # between 20% and 40%, in total variance


def test_screen_finds_bull_put_spread_when_vrp_and_trend_ok():
    m, cands = vrp.screen(snap(), closes(), TODAY, cfg_xyz(), "XYZ")
    assert m["iv_rv_spread"] >= 0.03 and m["trend"] == "up"
    assert len(cands) == 1
    c = cands[0]
    assert c["strategy"] == "BULL_PUT_SPREAD" and 30 <= c["dte"] <= 45
    assert c["short_strike"] == 87.0 and c["long_strike"] == 82.0 and 0.15 <= abs(c["short_delta"]) <= 0.25
    assert c["credit_limit"] >= 0.15 * 5 and c["max_loss_per_contract"] == round((5 - c["credit_limit"]) * 100 + 1.3, 2)


def test_screen_vetoes_without_vrp_or_trend_or_liquidity():
    m, c = vrp.screen(snap(iv=0.02), closes(), TODAY, cfg_xyz(), "XYZ")   # IV below RV: no trade
    assert c == [] and "no trade" in m["reasons"][0]
    m, c = vrp.screen(snap(), closes()[::-1][:60][::-1][:5] + [100.0] * 55, TODAY, cfg_xyz(), "XYZ")   # flat tape: no clear structure
    assert c == [] and m["trend"] == "mixed"
    m, c = vrp.screen(snap(spread=1.0), closes(), TODAY, cfg_xyz(), "XYZ")   # wide bid-ask
    assert c == []
    m, c = vrp.screen(snap(), closes(n=20), TODAY, cfg_xyz(), "XYZ")   # too little history for RV30
    assert c == [] and m["iv_rv_spread"] is None


def approve(c, **kw):
    d = {"ticker": c["ticker"], "strategy": c["strategy"], "expiration": c["expiration"], "short_strike": c["short_strike"],
         "long_strike": c["long_strike"], "decision": "APPROVE", "confidence_score": 70, "binary_catalyst_detected": False,
         "sector": c["sector"], "veto_reasons": [], "concise_rationale": "VRP is positive and the strikes sit below support."}
    d.update(kw)
    return d


FLAT = {**{k: v for k, v in CFG.items() if k != "earned_sizing"}, "risk_per_trade_frac": 0.02}


def test_gate_sizes_by_two_percent_and_heat():
    _, (c,) = vrp.screen(snap(), closes(), TODAY, cfg_xyz(), "XYZ")
    ok, why, n = vrp.gate(approve(c), [c], [], 100000, FLAT)
    assert ok and n == int(2000 // c["max_loss_per_contract"]) == 4
    ok, why, n = vrp.gate(approve(c), [c], [{"ticker": "AAA", "sector": "Other", "max_loss": 9000}], 100000, FLAT)   # heat cap leaves $1,000
    assert ok and n == 2
    ok, why, n = vrp.gate(approve(c), [c], [{"ticker": "AAA", "sector": "Other", "max_loss": 9900}], 100000, FLAT)
    assert not ok and "heat" in why[0]
    ok, why, n = vrp.gate(approve(c), [c], [], 10000, FLAT)   # $10k account: one contract risks $403 > $200
    assert not ok and "cap" in why[0]
    ok, why, n = vrp.gate(approve(c), [c], [], 100000, CFG)   # earned sizing: a new scenario starts in probation (0.5% = $500)
    assert ok and n == 1 and "tier 0" in why[0]


def test_gate_vetoes():
    _, (c,) = vrp.screen(snap(), closes(), TODAY, cfg_xyz(), "XYZ")
    assert not vrp.gate(approve(c, decision="VETO", veto_reasons=["earnings"]), [c], [], 100000, CFG)[0]
    assert "binary" in vrp.gate(approve(c, binary_catalyst_detected=True), [c], [], 100000, CFG)[1][0]
    assert "not a screened candidate" in vrp.gate(approve(c, short_strike=86.0), [c], [], 100000, CFG)[1][0]
    assert "sector" in vrp.gate(approve(c), [c], [{"ticker": "AAA", "sector": "Test Sector", "max_loss": 100}], 100000, CFG)[1][0]
    assert "already holding" in vrp.gate(approve(c), [c], [{"ticker": "XYZ", "sector": "Else", "max_loss": 100}], 100000, CFG)[1][0]
    bad = approve(c)
    del bad["sector"]
    assert "schema" in vrp.gate(bad, [c], [], 100000, CFG)[1][0]
    assert vrp.validate(approve(c, strategy="LONG_CALL")) and vrp.validate(approve(c, confidence_score=300))
    assert vrp.validate(approve(c, decision="VETO"))   # a veto must say why


def pos(sym, qty, avg):
    return {"asset_class": "us_option", "symbol": sym, "qty": str(qty), "avg_entry_price": str(avg)}


def test_spreads_from_positions_pairs_and_alarms():
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -2, 1.50), pos("SPY270125P00395000", 2, 0.60),
                                         {"asset_class": "us_equity", "symbol": "SGOV", "qty": "249", "avg_entry_price": "100"}], CFG)
    assert al == [] and len(sp) == 1
    s = sp[0]
    assert s["contracts"] == 2 and s["width"] == 5 and s["entry_credit"] == 0.9 and s["max_loss"] == 820.0
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -1, 1.50)], CFG)   # a naked short is an alarm
    assert sp == [] and "defined-risk" in al[0]
    sp, al = vrp.spreads_from_positions([pos("SPY270125P00400000", -1, 1.50), pos("SPY270125P00405000", 1, 2.0)], CFG)   # long above a short put
    assert sp == [] and "does not cover" in al[0]


def test_exit_signals():
    s = {"short_symbol": "S", "long_symbol": "L", "entry_credit": 1.0, "expiry": (TODAY + dt.timedelta(days=20)).isoformat()}

    def q(cost):   # cost to close = short mid - long mid (the long leg is worth $0.01)
        return {"S": {"bid": cost + 0.01, "ask": cost + 0.01}, "L": {"bid": 0.01, "ask": 0.01}}
    assert vrp.exit_signal(s, q(0.45), TODAY, CFG)[0] == "TAKE_PROFIT"
    assert vrp.exit_signal(s, q(0.60), TODAY, CFG) is None
    assert vrp.exit_signal(s, q(2.80), TODAY, CFG)[0] == "STOP_LOSS"
    assert vrp.exit_signal(s, q(2.70), TODAY, CFG) is None
    s7 = {**s, "expiry": (TODAY + dt.timedelta(days=7)).isoformat()}
    assert vrp.exit_signal(s7, q(0.9), TODAY, CFG)[0] == "DTE_EXIT"
    assert vrp.exit_signal(s, {"S": {"bid": 0, "ask": 0}}, TODAY, CFG) is None   # no quote: do nothing, never guess


def test_earned_sizing_ladder():
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "desk.json")))
    k = "BULL_PUT_SPREAD|up"
    t = lambda *p: [{"scenario": k, "pnl": x} for x in p]
    assert vrp.earned_risk_frac([], k, cfg)[0] == 0.005                          # probation
    assert vrp.earned_risk_frac(t(50, 40, 60), k, cfg)[0] == 0.02                # 3 trades, 3 wins
    assert vrp.earned_risk_frac(t(50, 40, -30), k, cfg)[0] == 0.005              # 2 of 3 = 67% < 70%: still probation
    assert vrp.earned_risk_frac(t(*([50] * 5 + [-30])), k, cfg)[0] == 0.04       # 6 trades
    assert vrp.earned_risk_frac(t(*([50] * 14 + [-30])), k, cfg)[0] == 0.10      # 15 trades, 93% wins: top tier
    assert vrp.earned_risk_frac(t(*([50] * 12 + [-30] * 3)), k, cfg)[0] == 0.08  # top tier, 3 straight losses: down one tier
    assert vrp.earned_risk_frac(t(50, -80, 40, -90, 30, 20), k, cfg)[0] == 0.005  # win rate under 70%
    other = [{"scenario": "BEAR_CALL_SPREAD|down", "pnl": 50}] * 20
    assert vrp.earned_risk_frac(other, k, cfg)[0] == 0.005                        # other scenarios do not count
    assert vrp.earned_risk_frac(t(*([50] * 40)), k, cfg)[0] <= cfg["risk_per_trade_frac"]


def test_test_spreads_are_watched():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "ops"))
    import test_trade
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
    import metrics as m
    ts = [{"id": "a", "strategy": "x", "pnl": 40, "orders": 2}, {"id": "b", "strategy": "x", "pnl": -100, "orders": 2},
          {"id": "c", "strategy": "y", "pnl": 20, "orders": 2}]
    s = m.score(ts)     # no links: each trade is its own strategy
    assert (s["total"]["wins"], s["total"]["closed"], s["total"]["revenue"], s["types_in_profit"]) == (2, 3, -40, 1)
    assert s["types"]["x"]["success_rate"] == 0.5 and s["types"]["x"]["revenue_per_order"] == -15
    links = [{"strategy_id": "S1", "name": "combo", "trade": t} for t in ("a", "b")]
    s = m.score(ts, links)      # one winner and one bigger loser together are one losing strategy
    assert (s["total"]["wins"], s["total"]["closed"], s["types"]["combo"]["wins"], s["types"]["combo"]["revenue"]) == (1, 2, 0, -60)
    s = m.score(ts, links + [{"strategy_id": "S1", "name": "combo", "trade": "z"}], ["z"])   # still open: not scored yet
    assert (s["total"]["closed"], s["open"][0]["open"], s["open"][0]["pnl"], s["revenue_all_trades"]) == (1, 1, -60, -40)
    assert m.link("S2", "n", ["z"], ["z"], links)[0]["trade"] == "z"
    for bad in (lambda: m.link("S2", "n", ["c"], ["z"], links), lambda: m.link("S2", "n", ["a"], ["a"], links),
                lambda: m.link("S1", "other", ["z"], ["z"], links)):
        with pytest.raises(SystemExit):
            bad()
    assert m.score([])["total"]["success_rate"] is None
    misses = [{"trade": t, "stage": g, "seat": "", "why": ""} for t, g in (("b", "event-check"), ("b", "data"), ("a", "data"), ("z", "data"))]
    r = m.miss_losses(ts, misses)   # b once at its root stage; a won; z is still open
    assert (r["count"], r["dollars"], r["by_stage"]["event-check"]["count"], r["by_stage"]["data"]["count"], len(r["open"])) == (1, -100, 1, 0, 1)


def test_api_guardrail_uses_earlier_days_p95():
    import metrics as m
    row = lambda d, ms, ok=True: {"time": f"2026-12-{d}T11:00:00-05:00", "kind": "stock-data", "seat": "quant-researcher", "ms": ms, "ok": ok}
    assert m.p95(list(range(1, 101))) == 95
    calls = [row(21, i) for i in range(1, 101)] + [row(22, 50)] * 17 + [row(22, 200)] * 3 + [row(22, 10, False)]
    h, limit = m.api_health(calls, dt.date(2026, 12, 22))
    assert limit == {"stock-data": 95}
    assert (h["quant-researcher"]["calls"], h["quant-researcher"]["failed"], h["quant-researcher"]["slow"]) == (21, 1, 3)
    assert m.api_health(calls[100:], dt.date(2026, 12, 22))[1] == {}   # no baseline, no verdict


def test_missed_slots_and_stop_stage():
    import metrics as m
    t = lambda h, mi: dt.datetime(2026, 12, 22, h, mi, tzinfo=m.ET)
    day, pings = dt.date(2026, 12, 22), [t(10, 36), t(12, 40)]
    assert m.missed_slots(pings, day, t(16, 0), t(14, 0), t(9, 0)) == ["11:35", "13:35"]
    assert m.missed_slots(pings, day, t(13, 0), t(16, 0), t(9, 0)) == ["11:35"]   # early close
    assert m.missed_slots(pings, day, t(16, 0), t(13, 40), t(12, 0)) == []        # logging began at noon; 13:35 still in grace
    assert m.stop_miss(1.5, 4.2, 1.75, [], False) is None
    assert m.stop_miss(1.5, 4.8, 1.75, [], False) == "price-gap"
    assert m.stop_miss(1.5, 4.8, 1.75, [], True) == "schedule"
    assert m.stop_miss(1.5, 4.8, 1.75, ["NO_QUOTE"], True) == "data"
    assert m.stop_miss(1.5, 4.8, 1.75, ["STOP_LOSS"], False) == "execution"
