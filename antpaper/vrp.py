"""Desk v2 (rules 2.0.0): VRP credit-spread screener, JSON decision gate, and automatic exits.

Pure functions, no network: the runner (run_desk.py) fetches data and places orders.
- screen(): candidates where IV30 - RV30 >= 3 vol points, 30-45 DTE, short leg 0.15-0.25 delta, liquid legs.
- validate(): the strict JSON decision schema the agents must return.
- gate(): hard guardrails no agent can override: earned risk per trade (cap 10%), 10% portfolio heat, 1 position per
  sector, the decision must match a screened candidate, no binary catalyst.
- spreads_from_positions() + exit_signal(): rebuild spreads from the broker's positions and close at
  50% of max profit, a loss of 1.75x the credit, or 7 days to expiry. Unpaired legs are an alarm.
"""
import datetime as dt
import math
import re

OCC = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")
STRATEGIES = ("BULL_PUT_SPREAD", "BEAR_CALL_SPREAD")
SCHEMA = {"ticker": str, "strategy": str, "expiration": str, "short_strike": (int, float), "long_strike": (int, float),
          "decision": str, "confidence_score": (int, float), "binary_catalyst_detected": bool, "sector": str,
          "veto_reasons": list, "concise_rationale": str}


def mid(q):
    if not q or q.get("bid") is None or q.get("ask") is None or q["ask"] <= 0 or q["ask"] < q["bid"]:
        return None
    return (q["bid"] + q["ask"]) / 2


def parse_occ(sym):
    m = OCC.match(sym)
    if not m:
        return None
    root, ymd, right, k = m.groups()
    return {"root": root, "expiry": dt.date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6])), "right": right,
            "strike": int(k) / 1000.0}


# ---------------------------------------------------------------- volatility
def realized_vol(closes, window):
    c = [x for x in closes if x and x > 0][-(window + 1):]
    if len(c) < window + 1:
        return None
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 252)


def atm_iv(options, spot, expiry):
    rows = [o for o in options if o["expiry"] == expiry and o.get("iv")]
    if not rows:
        return None
    k = min({o["strike"] for o in rows}, key=lambda s: abs(s - spot))
    ivs = [o["iv"] for o in rows if o["strike"] == k]
    return sum(ivs) / len(ivs)


def iv_30(options, spot, today, days=30):
    """ATM implied vol at `days`, interpolated in total variance between the expiries around it."""
    pts = []
    for e in sorted({o["expiry"] for o in options}):
        t = (dt.date.fromisoformat(e) - today).days
        iv = atm_iv(options, spot, e) if t > 0 else None
        if iv:
            pts.append((t, iv))
    if not pts:
        return None
    below = [p for p in pts if p[0] <= days]
    above = [p for p in pts if p[0] >= days]
    if below and above:
        (t1, v1), (t2, v2) = below[-1], above[0]
        if t1 == t2:
            return v1
        w = (days - t1) / (t2 - t1)
        var = (1 - w) * v1 * v1 * t1 + w * v2 * v2 * t2
        return math.sqrt(var / days)
    return (below[-1] if below else above[0])[1]


def trend(closes, fast, slow, spot):
    if len(closes) < slow:
        return "unknown", None, None
    f, s = sum(closes[-fast:]) / fast, sum(closes[-slow:]) / slow
    if spot > f > s:
        return "up", f, s
    if spot < f < s:
        return "down", f, s
    return "mixed", f, s


# ---------------------------------------------------------------- screener
def leg_ok(q, cfg):
    m = mid(q)
    if m is None or q["bid"] < cfg["min_bid"]:
        return False
    spr = q["ask"] - q["bid"]
    return spr <= cfg["max_leg_spread_abs"] or spr <= cfg["max_leg_spread_rel"] * m


def screen(snap, closes, today, cfg, name):
    """Return (metrics, candidates). Deterministic: same snapshot in, same candidates out."""
    u = next(x for x in cfg["universe"] if x["symbol"] == name)
    spot, opts = snap["spot"], snap["options"]
    iv = iv_30(opts, spot, today, cfg["iv_target_days"])
    rv = realized_vol(closes, cfg["rv_window"])
    tr, f, s = trend(closes, cfg["trend_fast"], cfg["trend_slow"], spot)
    lo20 = min(closes[-cfg["trend_fast"]:]) if len(closes) >= cfg["trend_fast"] else None
    hi20 = max(closes[-cfg["trend_fast"]:]) if len(closes) >= cfg["trend_fast"] else None
    spread = (iv - rv) if iv is not None and rv is not None else None
    metrics = {"ticker": name, "sector": u["sector"], "spot": spot, "asof": snap.get("asof"), "iv30": iv, "rv30": rv,
               "iv_rv_spread": spread, "trend": tr, "sma_fast": f, "sma_slow": s, "low20": lo20, "high20": hi20,
               "reasons": []}
    if spread is None:
        metrics["reasons"].append("no IV or RV: no trade")
        return metrics, []
    if spread < cfg["min_iv_rv_spread"]:
        metrics["reasons"].append(f"IV30 {iv:.1%} - RV30 {rv:.1%} = {spread:+.1%} < {cfg['min_iv_rv_spread']:.0%}: no trade")
        return metrics, []
    exps = sorted({o["expiry"] for o in opts if cfg["min_dte"] <= (dt.date.fromisoformat(o["expiry"]) - today).days <= cfg["max_dte"]},
                  key=lambda e: abs((dt.date.fromisoformat(e) - today).days - cfg["target_dte"]))
    if not exps:
        metrics["reasons"].append(f"no expiry {cfg['min_dte']}-{cfg['max_dte']} days out: no trade")
        return metrics, []
    expiry = exps[0]
    strategies = {"up": ["BULL_PUT_SPREAD"], "down": ["BEAR_CALL_SPREAD"]}.get(tr, [])
    if not strategies:
        metrics["reasons"].append(f"trend {tr}: no clear structure, default is no trade")
    by_key = {(o["expiry"], o["right"], o["strike"]): o for o in opts}
    cands = []
    for strat in strategies:
        right = "P" if strat == "BULL_PUT_SPREAD" else "C"
        shorts = [o for o in opts if o["expiry"] == expiry and o["right"] == right and o.get("delta") is not None
                  and cfg["short_delta_min"] <= abs(o["delta"]) <= cfg["short_delta_max"]]
        shorts.sort(key=lambda o: abs(abs(o["delta"]) - cfg["short_delta_target"]))
        for sh in shorts:
            k_long = sh["strike"] - u["width"] if right == "P" else sh["strike"] + u["width"]
            lg = by_key.get((expiry, right, k_long))
            if not lg or not leg_ok(sh, cfg) or not leg_ok(lg, cfg):
                continue
            if cfg.get("require_support") and (sh["strike"] > lo20 if right == "P" else sh["strike"] < hi20):
                continue    # D2: sell puts only below the 20-day low, calls only above the 20-day high
            credit_mid = mid(sh) - mid(lg)
            slip = cfg["slippage_frac"] * ((sh["ask"] - sh["bid"]) + (lg["ask"] - lg["bid"]))
            credit = round(credit_mid - slip, 2)
            if credit < cfg["min_credit_frac"] * u["width"]:
                continue
            max_loss = round((u["width"] - credit) * 100 + 2 * cfg["commission_per_contract"], 2)
            be = sh["strike"] - credit if right == "P" else sh["strike"] + credit
            cands.append({"ticker": name, "sector": u["sector"], "strategy": strat, "expiration": expiry,
                          "dte": (dt.date.fromisoformat(expiry) - today).days,
                          "short_strike": sh["strike"], "long_strike": k_long, "short_symbol": sh["symbol"],
                          "long_symbol": lg["symbol"], "short_delta": round(sh["delta"], 3),
                          "short_quote": [sh["bid"], sh["ask"]], "long_quote": [lg["bid"], lg["ask"]],
                          "credit_mid": round(credit_mid, 3), "credit_limit": credit, "width": u["width"],
                          "credit_frac": round(credit / u["width"], 3), "max_loss_per_contract": max_loss,
                          "breakeven": round(be, 2), "pop_approx": round(1 - abs(sh["delta"]), 3),
                          "short_vs_low20": round(sh["strike"] / lo20 - 1, 4) if lo20 and right == "P" else None,
                          "short_vs_high20": round(sh["strike"] / hi20 - 1, 4) if hi20 and right == "C" else None,
                          "iv30": round(iv, 4), "rv30": round(rv, 4), "iv_rv_spread": round(spread, 4)})
            break  # one candidate per structure: the liquid strike nearest the target delta
    if strategies and not cands:
        metrics["reasons"].append("no liquid strike pair passed the delta, bid-ask, 20-day range and credit checks")
    return metrics, cands


# ---------------------------------------------------------------- decision schema and gate
def validate(d):
    errs = []
    if not isinstance(d, dict):
        return ["decision is not a JSON object"]
    for k, t in SCHEMA.items():
        if k not in d:
            errs.append(f"missing '{k}'")
        elif not isinstance(d[k], t) or (t is not bool and isinstance(d[k], bool)):
            errs.append(f"'{k}' has the wrong type")
    if errs:
        return errs
    if d["strategy"] not in STRATEGIES:
        errs.append("strategy must be BULL_PUT_SPREAD or BEAR_CALL_SPREAD")
    if d["decision"] not in ("APPROVE", "VETO"):
        errs.append("decision must be APPROVE or VETO")
    if not 0 <= d["confidence_score"] <= 100:
        errs.append("confidence_score must be 0-100")
    try:
        dt.date.fromisoformat(d["expiration"])
    except ValueError:
        errs.append("expiration must be YYYY-MM-DD")
    if d["decision"] == "VETO" and not d["veto_reasons"]:
        errs.append("a VETO needs veto_reasons")
    return errs


# ---------------------------------------------------------------- earned sizing
def scenario_key(c):
    """Scenario a trade belongs to for sizing: structure and trend (e.g. BULL_PUT_SPREAD|up)."""
    return f"{c['strategy']}|{(c.get('metrics') or {}).get('trend', '?')}"


def earned_risk_frac(trades, key, cfg):
    """Risk fraction this scenario has earned. New scenarios start in probation; each tier needs N closed trades in
    the same scenario with a win rate and profit factor above the bars; a run of losses drops it one tier.
    Never above cfg['risk_per_trade_frac'] (the client's hard cap)."""
    e = cfg.get("earned_sizing")
    cap = cfg["risk_per_trade_frac"]
    if not e:
        return cap, "no earned-sizing rules: flat cap"
    own = [t for t in trades if t.get("scenario") == key]
    wins = [t["pnl"] for t in own if t["pnl"] > 0]
    losses = [-t["pnl"] for t in own if t["pnl"] <= 0]
    tier, frac = 0, e["probation_risk_frac"]
    if own:
        wr = len(wins) / len(own)
        pf = (sum(wins) / sum(losses)) if losses else float("inf")
        if wr >= e["min_win_rate"] and pf >= e["min_profit_factor"]:
            for i, t in enumerate(sorted(e["tiers"], key=lambda t: t["min_trades"]), 1):
                if len(own) >= t["min_trades"]:
                    tier, frac = i, t["risk_frac"]
    recent = own[-e["demote_window"]:]
    if tier > 0 and sum(1 for t in own[-e["demote_after_losses"]:] if t["pnl"] <= 0) >= e["demote_after_losses"] \
            or (tier > 0 and recent and sum(t["pnl"] for t in recent) < 0):
        tier -= 1
        tiers = sorted(e["tiers"], key=lambda t: t["min_trades"])
        frac = tiers[tier - 1]["risk_frac"] if tier > 0 else e["probation_risk_frac"]
    frac = min(frac, cap)
    return frac, f"{key}: {len(own)} closed trade(s), tier {tier}, risk {frac * 100:.1f}% of equity (cap {cap * 100:.0f}%)"


def gate(d, candidates, open_spreads, equity, cfg, trades=None):
    """Hard guardrails. Returns (ok, reasons, contracts)."""
    errs = validate(d)
    if errs:
        return False, ["schema: " + e for e in errs], 0
    if d["decision"] != "APPROVE":
        return False, ["agents vetoed: " + "; ".join(d["veto_reasons"])], 0
    if d["binary_catalyst_detected"]:
        return False, ["binary catalyst detected: veto"], 0
    c = next((c for c in candidates if c["ticker"] == d["ticker"] and c["strategy"] == d["strategy"]
              and c["expiration"] == d["expiration"] and abs(c["short_strike"] - d["short_strike"]) < 1e-6
              and abs(c["long_strike"] - d["long_strike"]) < 1e-6), None)
    if c is None:
        return False, ["not a screened candidate: agents may only approve what Python screened"], 0
    reasons = []
    if any(s["ticker"] == c["ticker"] for s in open_spreads):
        reasons.append(f"already holding {c['ticker']}")
    same = sum(1 for s in open_spreads if s.get("sector") == c["sector"])
    if same >= cfg["max_positions_per_sector"]:
        reasons.append(f"sector {c['sector']} already has {same} open position(s)")
    frac, tier_note = earned_risk_frac(trades or [], scenario_key(c), cfg)
    cap = frac * equity
    n = int(cap // c["max_loss_per_contract"])
    if n < 1:
        reasons.append(f"one contract risks ${c['max_loss_per_contract']:,.0f} > earned cap ${cap:,.0f} ({tier_note})")
    heat = sum(s["max_loss"] for s in open_spreads)
    if n >= 1 and heat + n * c["max_loss_per_contract"] > cfg["max_heat_frac"] * equity:
        n = int((cfg["max_heat_frac"] * equity - heat) // c["max_loss_per_contract"])
        if n < 1:
            reasons.append(f"portfolio heat ${heat:,.0f} leaves no room under the 10% cap ${cfg['max_heat_frac'] * equity:,.0f}")
    if reasons:
        return False, reasons, 0
    return True, [f"{n} contract(s): max loss ${n * c['max_loss_per_contract']:,.0f} <= earned cap ${cap:,.0f} [{tier_note}]; "
                  f"heat after ${heat + n * c['max_loss_per_contract']:,.0f} <= ${cfg['max_heat_frac'] * equity:,.0f}"], n


# ---------------------------------------------------------------- positions and exits
def spreads_from_positions(positions, cfg):
    """Group the broker's option positions into spreads (one short + one long, same root, expiry and right).
    Returns (spreads, alarms). A short leg without its long leg is an alarm: risk is not defined."""
    sectors = {u["symbol"]: u["sector"] for u in cfg["universe"]}
    groups = {}
    for p in positions:
        if p.get("asset_class") != "us_option":
            continue
        o = parse_occ(p["symbol"])
        if not o:
            continue
        groups.setdefault((o["root"], o["expiry"], o["right"]), []).append({**o, "symbol": p["symbol"],
                                                                         "qty": int(float(p["qty"])),
                                                                         "avg": float(p["avg_entry_price"])})
    spreads, alarms = [], []
    for (root, exp, right), legs in groups.items():
        shorts = [l for l in legs if l["qty"] < 0]
        longs = [l for l in legs if l["qty"] > 0]
        if len(shorts) != 1 or len(longs) != 1 or -shorts[0]["qty"] != longs[0]["qty"]:
            alarms.append(f"{root} {exp} {right}: legs do not form one defined-risk spread ({[(l['symbol'], l['qty']) for l in legs]})")
            continue
        sh, lg = shorts[0], longs[0]
        if (right == "P" and lg["strike"] >= sh["strike"]) or (right == "C" and lg["strike"] <= sh["strike"]):
            alarms.append(f"{root} {exp} {right}: long leg does not cover the short")
            continue
        n, width = lg["qty"], abs(sh["strike"] - lg["strike"])
        credit = round(sh["avg"] - lg["avg"], 4)
        spreads.append({"ticker": root, "sector": sectors.get(root, root), "expiry": exp.isoformat(), "right": right,
                        "short_symbol": sh["symbol"], "long_symbol": lg["symbol"], "short_strike": sh["strike"],
                        "long_strike": lg["strike"], "contracts": n, "entry_credit": credit, "width": width,
                        "max_loss": round((width - credit) * 100 * n, 2)})
    return spreads, alarms


def exit_signal(s, quotes, today, cfg):
    """Close reason for an open spread, or None. Uses the cost to close now (buy short at ask, sell long at bid)."""
    dte = (dt.date.fromisoformat(s["expiry"]) - today).days
    if dte <= cfg["exit_dte"]:
        return ("DTE_EXIT", f"{dte} days to expiry <= {cfg['exit_dte']}: close, no expiration-week risk")
    qs, ql = quotes.get(s["short_symbol"]), quotes.get(s["long_symbol"])
    if mid(qs) is None or mid(ql) is None:
        return None
    cost = mid(qs) - mid(ql)
    if cost <= (1 - cfg["take_profit_frac"]) * s["entry_credit"]:
        return ("TAKE_PROFIT", f"close cost {cost:.2f} <= {1 - cfg['take_profit_frac']:.0%} of credit {s['entry_credit']:.2f}")
    if cost - s["entry_credit"] >= cfg["stop_loss_mult"] * s["entry_credit"]:
        return ("STOP_LOSS", f"loss {cost - s['entry_credit']:.2f}/sh >= {cfg['stop_loss_mult']}x credit {s['entry_credit']:.2f}")
    return None
