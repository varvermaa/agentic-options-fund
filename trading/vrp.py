"""VRP credit-spread screen, decision check, hard gate and exit signals; pure functions, no network."""
import datetime as dt
import math
import re
from collections.abc import Mapping
from typing import Any, cast

from config.firm import MAX_FUND_LOSS_AT_RISK
from contracts.contract import Candidate, ClosedTrade, Decision, ExitRule, OpenRisk, Option, Quote, Right, Snapshot, Spread, Strategy
from contracts.validate import contract_problems

OCC = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")
WORTHLESS_ASK = 0.10


def mid(q: Quote | None) -> float | None:
    if not q or q.get("bid") is None or q.get("ask") is None or q["ask"] <= 0 or q["ask"] < q["bid"]:
        return None
    return (q["bid"] + q["ask"]) / 2


def parse_occ(sym: str) -> dict[str, Any] | None:
    m = OCC.match(sym)
    if not m:
        return None
    root, ymd, right, k = m.groups()
    return {"root": root, "expiry": dt.date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6])), "right": right,
            "strike": int(k) / 1000.0}


def payable_equity(equity: float, positions: list[dict[str, Any]]) -> float:
    """Account equity with each option group (underlying, expiry) valued within what it can pay at expiry."""
    groups: dict[tuple[str, dt.date], list[tuple[dict[str, Any], float, float]]] = {}
    for p in positions:
        o = parse_occ(p["symbol"])
        if o:
            groups.setdefault((o["root"], o["expiry"]), []).append((o, float(p["qty"]), float(p["market_value"])))
    for legs in groups.values():
        strikes = [o["strike"] for o, _, _ in legs]
        payoffs = [sum(100 * qty * max(0.0, spot - o["strike"] if o["right"] == "C" else o["strike"] - spot) for o, qty, _ in legs)
                   for spot in (0.0, *strikes, max(strikes) + 1)]
        calls_held = sum(qty for o, qty, _ in legs if o["right"] == "C")
        mark = sum(value for _, _, value in legs)
        floor = min(payoffs) if calls_held >= 0 else -math.inf
        ceiling = max(payoffs) if calls_held <= 0 else math.inf
        equity += min(max(mark, floor), ceiling) - mark
    return equity


def realized_vol(closes: list[float], window: int) -> float | None:
    c = [x for x in closes if x and x > 0][-(window + 1):]
    if len(c) < window + 1:
        return None
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1) * 252)


def atm_iv(options: list[Option], spot: float, expiry: str) -> float | None:
    rows = [o for o in options if o["expiry"] == expiry and o.get("iv")]
    if not rows:
        return None
    k = min({o["strike"] for o in rows}, key=lambda s: abs(s - spot))
    ivs = [iv for o in rows if o["strike"] == k and (iv := o.get("iv"))]
    return sum(ivs) / len(ivs)


def iv_30(options: list[Option], spot: float, today: dt.date, days: int = 30) -> float | None:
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


def trend(closes: list[float], fast: int, slow: int, spot: float) -> tuple[str, float | None, float | None]:
    if len(closes) < slow:
        return "unknown", None, None
    f, s = sum(closes[-fast:]) / fast, sum(closes[-slow:]) / slow
    if spot > f > s:
        return "up", f, s
    if spot < f < s:
        return "down", f, s
    return "mixed", f, s


def leg_ok(q: Quote, cfg: dict[str, Any]) -> bool:
    m = mid(q)
    if m is None or q["bid"] < cfg["min_bid"]:
        return False
    spr = q["ask"] - q["bid"]
    return spr <= cfg["max_leg_spread_abs"] or spr <= cfg["max_leg_spread_rel"] * m


def strike_is_inside_20_day_range(right: Right, strike: float, low20: float | None, high20: float | None) -> bool:
    """D2: sell puts only below the 20-day low, calls only above the 20-day high."""
    bound = low20 if right == "P" else high20
    assert bound is not None
    return strike > bound if right == "P" else strike < bound


def _delta(o: Option) -> float:
    delta = o.get("delta")
    assert delta is not None
    return delta


def delta_ok(delta: float, cfg: dict[str, Any]) -> bool:
    return bool(cfg["short_delta_min"] <= abs(delta) <= cfg["short_delta_max"])


def priced(short: Quote, long: Quote, delta: float, right: Right, strike: float, width: float, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """A spread's figures at these two quotes; None when a leg is not tradable or the credit is under the desk's minimum."""
    short_mid, long_mid = mid(short), mid(long)
    if short_mid is None or long_mid is None or not leg_ok(short, cfg) or not leg_ok(long, cfg):
        return None
    credit_mid = short_mid - long_mid
    credit = round(credit_mid - cfg["slippage_frac"] * ((short["ask"] - short["bid"]) + (long["ask"] - long["bid"])), 2)
    if credit < cfg["min_credit_frac"] * width:
        return None
    return {"short_delta": round(delta, 3), "short_quote": [short["bid"], short["ask"]], "long_quote": [long["bid"], long["ask"]],
            "credit_mid": round(credit_mid, 3), "credit_limit": credit, "credit_frac": round(credit / width, 3),
            "max_loss_per_contract": round((width - credit) * 100 + 2 * cfg["commission_per_contract"], 2),
            "breakeven": round(strike - credit if right == "P" else strike + credit, 2), "pop_approx": round(1 - abs(delta), 3)}


def screen(snap: Snapshot, closes: list[float], today: dt.date, cfg: dict[str, Any], name: str) -> tuple[dict[str, Any], list[Candidate]]:
    """Return (metrics, candidates). Deterministic: same snapshot in, same candidates out."""
    u = next(x for x in cfg["universe"] if x["symbol"] == name)
    spot, opts = snap["spot"], snap["options"]
    iv = iv_30(opts, spot, today, cfg["iv_target_days"])
    rv = realized_vol(closes, cfg["rv_window"])
    tr, f, s = trend(closes, cfg["trend_fast"], cfg["trend_slow"], spot)
    lo20 = min(closes[-cfg["trend_fast"]:]) if len(closes) >= cfg["trend_fast"] else None
    hi20 = max(closes[-cfg["trend_fast"]:]) if len(closes) >= cfg["trend_fast"] else None
    spread = (iv - rv) if iv is not None and rv is not None else None
    metrics: dict[str, Any] = {"ticker": name, "sector": u["sector"], "spot": spot, "asof": snap.get("asof"), "iv30": iv, "rv30": rv,
               "iv_rv_spread": spread, "trend": tr, "sma_fast": f, "sma_slow": s, "low20": lo20, "high20": hi20,
               "options_received": len(opts), "options_incomplete": sum(not o["bid"] or not o["ask"] or o.get("delta") is None for o in opts),
               "reasons": []}
    if iv is None or rv is None or spread is None:
        metrics["reasons"].append("no IV or RV: no trade")
        return metrics, []
    if spread < cfg["min_iv_rv_spread"]:
        metrics["reasons"].append(f"IV30 {iv:.1%} - RV30 {rv:.1%} = {spread:+.1%} < {cfg['min_iv_rv_spread']:.0%}: no trade")
        return metrics, []
    exps = sorted({o["expiry"] for o in opts if cfg["min_dte"] <= (dt.date.fromisoformat(o["expiry"]) - today).days <= cfg["max_dte"]},
                  key=lambda e: (abs((dt.date.fromisoformat(e) - today).days - cfg["target_dte"]), e))
    if not exps:
        metrics["reasons"].append(f"no expiry {cfg['min_dte']}-{cfg['max_dte']} days out: no trade")
        return metrics, []
    expiry = exps[0]
    structures_by_trend: dict[str, list[Strategy]] = {"up": ["BULL_PUT_SPREAD"], "down": ["BEAR_CALL_SPREAD"]}
    strategies = structures_by_trend.get(tr, [])
    if not strategies:
        metrics["reasons"].append(f"trend {tr}: no clear structure, default is no trade")
    by_key = {(o["expiry"], o["right"], o["strike"]): o for o in opts}
    cands: list[Candidate] = []
    for strat in strategies:
        right: Right = "P" if strat == "BULL_PUT_SPREAD" else "C"
        shorts_nearest_target_first = [o for o in opts if o["expiry"] == expiry and o["right"] == right and o.get("delta") is not None
                                       and delta_ok(_delta(o), cfg)]
        shorts_nearest_target_first.sort(key=lambda o: abs(abs(_delta(o)) - cfg["short_delta_target"]))
        for sh in shorts_nearest_target_first:
            k_long = sh["strike"] - u["width"] if right == "P" else sh["strike"] + u["width"]
            lg = by_key.get((expiry, right, k_long))
            if not lg or (cfg.get("require_support") and strike_is_inside_20_day_range(right, sh["strike"], lo20, hi20)):
                continue
            figures = priced(sh, lg, _delta(sh), right, sh["strike"], u["width"], cfg)
            if figures is None:
                continue
            cands.append(cast("Candidate", {
                "ticker": name, "sector": u["sector"], "strategy": strat, "expiration": expiry, "dte": (dt.date.fromisoformat(expiry) - today).days,
                "short_strike": sh["strike"], "long_strike": k_long, "short_symbol": sh["symbol"], "long_symbol": lg["symbol"], "width": u["width"],
                **figures,
                "short_vs_low20": round(sh["strike"] / lo20 - 1, 4) if lo20 and right == "P" else None,
                "short_vs_high20": round(sh["strike"] / hi20 - 1, 4) if hi20 and right == "C" else None,
                "iv30": round(iv, 4), "rv30": round(rv, 4), "iv_rv_spread": round(spread, 4)}))
            break
    if strategies and not cands:
        metrics["reasons"].append("no liquid strike pair passed the delta, bid-ask, 20-day range and credit checks")
    return metrics, cands


def validate(d: Any) -> list[str]:
    errs = contract_problems(d, Decision)
    if errs:
        return errs
    try:
        dt.date.fromisoformat(d["expiration"])
    except ValueError:
        errs.append("expiration must be YYYY-MM-DD")
    if d["decision"] == "VETO" and not d["veto_reasons"]:
        errs.append("a VETO needs veto_reasons")
    return errs


def scenario_key(c: Candidate) -> str:
    """Sizing scenario: structure and trend, e.g. BULL_PUT_SPREAD|up."""
    return f"{c['strategy']}|{(c.get('metrics') or {}).get('trend', '?')}"


def earned_risk_frac(trades: list[ClosedTrade], key: str, cfg: dict[str, Any]) -> tuple[float, str]:
    """Risk fraction this scenario has earned from its own closed trades, never above the client's hard cap."""
    e = cfg.get("earned_sizing")
    client_hard_cap = cfg["risk_per_trade_frac"]
    if not e:
        return client_hard_cap, "no earned-sizing rules: flat cap"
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
    frac = min(frac, client_hard_cap)
    return frac, f"{key}: {len(own)} closed trade(s), tier {tier}, risk {frac * 100:.1f}% of equity (cap {client_hard_cap * 100:.0f}%)"


def heat_cap(equity: float, spendable: float, cfg: dict[str, Any]) -> tuple[float, str]:
    """Portfolio heat limit in dollars and its name: the client's share of equity, within the maximum fund loss and spendable capital."""
    share = cfg["max_heat_frac"] * equity
    client_cap = min(share, MAX_FUND_LOSS_AT_RISK)
    if spendable < client_cap:
        return spendable, "spendable capital"
    return client_cap, f"${MAX_FUND_LOSS_AT_RISK:,} maximum loss" if client_cap < share else f"{cfg['max_heat_frac']:.0%} cap"


def gate(d: Any, candidates: list[Candidate], open_spreads: list[OpenRisk], equity: float, cfg: dict[str, Any],
         trades: list[ClosedTrade] | None = None, spendable: float = math.inf) -> tuple[bool, list[str], int]:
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
    cap, cap_name = (spendable, "spendable capital") if spendable < frac * equity else (frac * equity, "earned cap")
    n = int(cap // c["max_loss_per_contract"])
    if n < 1:
        reasons.append(f"one contract risks ${c['max_loss_per_contract']:,.0f} > {cap_name} ${cap:,.0f} ({tier_note})")
    heat = sum(s["max_loss"] for s in open_spreads)
    total_cap, total_cap_name = heat_cap(equity, spendable, cfg)
    if n >= 1 and heat + n * c["max_loss_per_contract"] > total_cap:
        n = int((total_cap - heat) // c["max_loss_per_contract"])
        if n < 1:
            reasons.append(f"portfolio heat ${heat:,.0f} leaves no room under the {total_cap_name} ${total_cap:,.0f}")
    if reasons:
        return False, reasons, 0
    return True, [f"{n} contract(s): max loss ${n * c['max_loss_per_contract']:,.0f} <= {cap_name} ${cap:,.0f} [{tier_note}]; "
                  f"heat after ${heat + n * c['max_loss_per_contract']:,.0f} <= ${total_cap:,.0f}"], n


def spreads_from_positions(positions: list[dict[str, Any]], cfg: dict[str, Any]) -> tuple[list[Spread], list[str]]:
    """Returns (spreads, alarms); a short leg without its long leg has undefined risk and is an alarm."""
    sectors = {u["symbol"]: u["sector"] for u in cfg["universe"]}
    groups: dict[tuple[str, dt.date, Right], list[dict[str, Any]]] = {}
    for p in positions:
        if p.get("asset_class") != "us_option":
            continue
        o = parse_occ(p["symbol"])
        if not o:
            continue
        groups.setdefault((o["root"], o["expiry"], o["right"]), []).append({**o, "symbol": p["symbol"],
                                                                         "qty": int(float(p["qty"])),
                                                                         "avg": float(p["avg_entry_price"])})
    spreads: list[Spread] = []
    alarms: list[str] = []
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


def exit_mids(s: Spread | dict[str, Any], quotes: Mapping[str, Quote]) -> tuple[float, float] | None:
    """(short, long) mids an exit can be judged on; None when a leg is unquoted, as is a short with no bid and an ask over WORTHLESS_ASK."""
    qs, ql = quotes.get(s["short_symbol"]), quotes.get(s["long_symbol"])
    short_mid, long_mid = mid(qs), mid(ql)
    if qs is None or short_mid is None or long_mid is None or (qs["bid"] == 0 and qs["ask"] > WORTHLESS_ASK):
        return None
    return short_mid, long_mid


def exit_signal(s: Spread | dict[str, Any], quotes: Mapping[str, Quote], today: dt.date, cfg: dict[str, Any]) -> tuple[ExitRule, str] | None:
    """Close reason for an open spread, or None; the cost to close is priced at mids."""
    dte = (dt.date.fromisoformat(s["expiry"]) - today).days
    if dte <= cfg["exit_dte"]:
        return ("DTE_EXIT", f"{dte} days to expiry <= {cfg['exit_dte']}: close, no expiration-week risk")
    mids = exit_mids(s, quotes)
    if mids is None:
        return None
    cost = mids[0] - mids[1]
    if cost <= (1 - cfg["take_profit_frac"]) * s["entry_credit"]:
        return ("TAKE_PROFIT", f"close cost {cost:.2f} <= {1 - cfg['take_profit_frac']:.0%} of credit {s['entry_credit']:.2f}")
    if cost - s["entry_credit"] >= cfg["stop_loss_mult"] * s["entry_credit"]:
        return ("STOP_LOSS", f"loss {cost - s['entry_credit']:.2f}/sh >= {cfg['stop_loss_mult']}x credit {s['entry_credit']:.2f}")
    return None
