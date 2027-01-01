"""Deterministic entry and exit rules R1-R13; every decision lists the rules that fired, with numbers."""
import datetime as dt
import math
from collections.abc import Mapping
from typing import Any

from contracts.contract import Option, Quote, Snapshot
from trading import pricing as px


def mid(o: Quote) -> float | None:
    b, a = o.get("bid") or 0.0, o.get("ask") or 0.0
    if a > 0 and 0 <= b <= a:
        return (a + b) / 2
    return None


def liquid(o: Quote, cfg: dict[str, Any]) -> bool:
    m = mid(o)
    if m is None or (o.get("bid") or 0) < cfg["min_bid"]:
        return False
    return (o["ask"] - o["bid"]) <= max(cfg["max_abs_spread"], cfg["max_rel_spread"] * m)


def fill_price(o: Quote, side: str, cfg: dict[str, Any]) -> float | None:
    """Paper fill: mid, worsened by slippage_frac of the bid-ask spread (R14)."""
    m = mid(o)
    if m is None:
        return None
    s = cfg["slippage_frac"] * (o["ask"] - o["bid"])
    return round(max(0.0, m + s if side == "buy" else m - s), 4)


def year_frac(expiry: dt.date, today: dt.date) -> float:
    return max((expiry - today).days, 0) / 365.0


def leg_iv(o: Option, spot: float, T: float, r: float) -> float | None:
    if o.get("iv"):
        return o["iv"]
    return px.implied_vol(mid(o), spot, o["strike"], T, r, o["right"])


def leg_delta(o: Option, spot: float, T: float, r: float) -> float:
    d = o.get("delta")
    if d is not None and d != 0:
        return d
    return px.bs_delta(spot, o["strike"], T, r, leg_iv(o, spot, T, r), o["right"])


def pick_expiry(options: list[Option], today: dt.date, cfg: dict[str, Any]) -> dt.date | None:
    exps = sorted({dt.date.fromisoformat(o["expiry"]) for o in options})
    cands = [e for e in exps if cfg["min_dte"] <= (e - today).days <= cfg["max_dte"]]
    if not cands:
        return None
    return min(cands, key=lambda e: (abs((e - today).days - cfg["target_dte"]), e))


def realized_vol(closes: list[float], n: int) -> float | None:
    if len(closes) < n + 1:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - n, len(closes))]
    mu = sum(rets) / n
    return math.sqrt(sum((x - mu) ** 2 for x in rets) / (n - 1) * 252)


def atm_iv(opts: list[Option], spot: float) -> float | None:
    strikes = sorted({o["strike"] for o in opts})
    if not strikes:
        return None
    k = min(strikes, key=lambda s: (abs(s - spot), s))
    ivs = [iv for o in opts if o["strike"] == k and (iv := o.get("iv"))]
    return sum(ivs) / len(ivs) if ivs else None


def closes_with_spot(history: list[dict[str, Any]], snap_date: dt.date, spot: float) -> list[float]:
    closes = [r["close"] for r in history if r["date"] < snap_date.isoformat()]
    return closes + [spot]


def _credit_spread(side_opts: list[Option], spot: float, T: float, cfg: dict[str, Any], right: str,
                   target_delta: float) -> tuple[dict[str, Any] | None, str | None]:
    r = cfg["risk_free_rate"]
    otm = [o for o in side_opts if (o["strike"] < spot if right == "P" else o["strike"] > spot) and liquid(o, cfg)]
    if not otm:
        return None, f"no liquid out-of-the-money {right} options"
    short = min(otm, key=lambda o: (abs(abs(leg_delta(o, spot, T, r)) - target_delta), o["strike"]))
    if right == "P":
        longs = [o for o in side_opts if o["strike"] <= short["strike"] - cfg["width"] + 1e-9 and liquid(o, cfg)]
        long = max(longs, key=lambda o: o["strike"]) if longs else None
    else:
        longs = [o for o in side_opts if o["strike"] >= short["strike"] + cfg["width"] - 1e-9 and liquid(o, cfg)]
        long = min(longs, key=lambda o: o["strike"]) if longs else None
    if long is None:
        return None, f"no liquid {right} wing at least ${cfg['width']:.2f} away"
    width = abs(short["strike"] - long["strike"])
    if width > cfg["max_width"] + 1e-9:
        return None, f"nearest liquid wing is ${width:.2f} wide (max ${cfg['max_width']:.2f})"
    sold, bought = fill_price(short, "sell", cfg), fill_price(long, "buy", cfg)
    assert sold is not None and bought is not None
    credit = sold - bought
    return {"short": short, "long": long, "width": width, "credit": round(credit, 4)}, None


def _leg(o: Option, side: str, spot: float, T: float, r: float) -> dict[str, Any]:
    middle = mid(o)
    assert middle is not None
    return {"symbol": o["symbol"], "right": o["right"], "strike": o["strike"], "side": side,
            "bid": o["bid"], "ask": o["ask"], "mid": round(middle, 4),
            "delta": round(leg_delta(o, spot, T, r), 4), "iv": round(leg_iv(o, spot, T, r) or 0, 4)}


def _size(max_loss_per_contract: float, collateral_per_contract: float, equity: float, cash: float, risk_frac: float) -> int:
    if max_loss_per_contract <= 0:
        return 0
    n = int(math.floor(risk_frac * equity / max_loss_per_contract))
    while n > 0 and n * collateral_per_contract > cash + 1e-9:
        n -= 1
    return n


def decide_entry(snap: Snapshot, history: list[dict[str, Any]], account: dict[str, Any], today: dt.date, cfg: dict[str, Any]) -> dict[str, Any]:
    """Returns a decision dict: action 'open' or 'none', with legs, size and the rules that fired."""
    r = cfg["risk_free_rate"]
    reasons: list[list[str]] = []
    out: dict[str, Any] = {"action": "none", "reasons": reasons, "metrics": {}}
    spot = snap["spot"]
    equity, cash = account["equity"], account["cash"]

    if account["open_positions"] >= cfg["max_open_positions"]:
        reasons.append(["R1", f"{account['open_positions']} position open; max is {cfg['max_open_positions']}. No new trade."])
        return out
    if equity < cfg["min_equity"]:
        reasons.append(["R1", f"Equity ${equity:,.2f} is below the ${cfg['min_equity']:,.0f} floor. Trading stops."])
        return out

    expiry = pick_expiry(snap["options"], today, cfg)
    if expiry is None:
        reasons.append(["R2", f"No expiry {cfg['min_dte']}-{cfg['max_dte']} days out. No trade."])
        return out
    dte = (expiry - today).days
    T = year_frac(expiry, today)
    reasons.append(["R2", f"Expiry {expiry.isoformat()} ({dte} days) is the closest to {cfg['target_dte']} days."])
    if any(expiry >= dt.date.fromisoformat(b) >= today for b in cfg["blackout_dates"]):
        reasons.append(["R2", "A blackout date (earnings or known event) falls before expiry. No trade."])
        return out
    events_inside_trade_life = [e for e in cfg.get("events", []) if today <= dt.date.fromisoformat(e["date"]) <= expiry]
    if any(e["effect"] == "block" for e in events_inside_trade_life):
        e = next(e for e in events_inside_trade_life if e["effect"] == "block")
        reasons.append(["R2", f"{e['kind']} on {e['date']} falls before expiry: a gap risk the spread can't price. No trade."])
        return out
    event_halves = [e for e in events_inside_trade_life if e["effect"] == "half"]
    exp_opts = [o for o in snap["options"] if o["expiry"] == expiry.isoformat()]

    closes = closes_with_spot(history, today, spot)
    iv7 = atm_iv(exp_opts, spot)
    rv = realized_vol(closes, cfg["rv_window"])
    rv_src = f"{cfg['rv_window']}-day realized"
    if rv is None:
        rv, rv_src = cfg["rv_fallback"], "fallback (not enough price history)"
    if iv7 is None:
        reasons.append(["R3", "No at-the-money implied volatility for that expiry. No trade."])
        return out
    ratio = iv7 / rv
    if ratio >= cfg["sell_if_iv_over_rv"]:
        regime, risk_frac = "sell", cfg["risk_frac_full"]
    elif ratio <= cfg["buy_if_iv_under_rv"]:
        regime, risk_frac = "buy", cfg["risk_frac_full"]
    else:
        regime, risk_frac = "neutral", cfg["risk_frac_neutral"]
    if event_halves:
        risk_frac /= 2
        reasons.append(["R2", f"{event_halves[0]['kind']} on {event_halves[0]['date']} is inside the trade: size halved."])
    reasons.append(["R3", f"Implied vol {iv7:.1%} vs {rv_src} vol {rv:.1%}: ratio {ratio:.2f} -> {regime} premium"
                          + (" at half size." if regime == "neutral" else ".")])

    n = cfg["trend_window"]
    tr: float | None
    if len(closes) >= n:
        sma = sum(closes[-n:]) / n
        tr = spot / sma - 1
        trend = "up" if tr >= cfg["trend_band"] else "down" if tr <= -cfg["trend_band"] else "flat"
        reasons.append(["R4", f"Price ${spot:.2f} vs {n}-day average ${sma:.2f} ({tr:+.1%}) -> trend {trend}."])
    else:
        tr, trend = None, "flat"
        reasons.append(["R4", f"Fewer than {n} closes; trend treated as flat."])
    out["metrics"] = {"expiry": expiry.isoformat(), "dte": dte, "iv_atm": round(iv7, 4), "rv": round(rv, 4),
                      "rv_source": rv_src, "iv_rv_ratio": round(ratio, 3), "regime": regime,
                      "trend_pct": None if tr is None else round(tr, 4), "trend": trend, "risk_frac": risk_frac}

    puts = [o for o in exp_opts if o["right"] == "P"]
    calls = [o for o in exp_opts if o["right"] == "C"]
    comm = cfg["commission_per_contract"]

    if regime in ("sell", "neutral"):
        if trend == "up":
            structure, parts = "put_credit_spread", [("P",)]
        elif trend == "down":
            structure, parts = "call_credit_spread", [("C",)]
        else:
            structure, parts = "iron_condor", [("P",), ("C",)]
        reasons.append(["R5", f"{regime.capitalize()} premium with a {trend} trend -> {structure.replace('_', ' ')}."])
        floor = cfg["condor_min_credit_frac"] if structure == "iron_condor" else cfg["min_credit_frac"]
        chosen: tuple[float, list[dict[str, Any]], float, float, str] | None = None
        tried: list[str] = []
        for target in cfg["short_delta_ladder"]:
            spreads: list[dict[str, Any]] = []
            err: str | None = None
            for (right,) in parts:
                sp, err = _credit_spread(puts if right == "P" else calls, spot, T, cfg, right, target)
                if sp is None:
                    break
                spreads.append(sp)
            if err:
                tried.append(f"{target:.2f} delta: {err}")
                continue
            credit = sum(x["credit"] for x in spreads)
            width = max(x["width"] for x in spreads)
            desc = " + ".join(f"sell {x['short']['strike']:g}{x['short']['right']} / buy {x['long']['strike']:g}{x['long']['right']}" for x in spreads)
            if credit >= floor * width:
                chosen = (target, spreads, credit, width, desc)
                break
            tried.append(f"{target:.2f} delta ({desc}): credit ${credit:.2f} < {floor:.0%} of ${width:g}")
        for t_ in tried:
            reasons.append(["R6", "Tried " + t_ + "."])
        if chosen is None:
            reasons.append(["R7", f"No rung of the delta ladder pays {floor:.0%} of width after slippage. No trade."])
            return out
        target, spreads, credit, width, desc = chosen
        legs = []
        for x in spreads:
            legs += [_leg(x["short"], "sell", spot, T, r), _leg(x["long"], "buy", spot, T, r)]
        reasons.append(["R6", f"Strikes nearest {target:.2f} delta, ${width:g} wide: {desc}."])
        reasons.append(["R7", f"Credit after slippage ${credit:.2f} = {credit / width:.0%} of width (floor {floor:.0%})."])
        n_legs = len(legs)
        max_loss = (width - credit) * 100 + 2 * n_legs * comm
        collateral = (width - credit) * 100 + n_legs * comm
        if structure == "put_credit_spread":
            s = spreads[0]
            pop = px.prob_above(spot, s["short"]["strike"] - credit, T, r, leg_iv(s["short"], spot, T, r))
        elif structure == "call_credit_spread":
            s = spreads[0]
            pop = 1 - px.prob_above(spot, s["short"]["strike"] + credit, T, r, leg_iv(s["short"], spot, T, r))
        else:
            p, c = spreads
            pop = px.prob_above(spot, p["short"]["strike"] - credit, T, r, leg_iv(p["short"], spot, T, r)) \
                - px.prob_above(spot, c["short"]["strike"] + credit, T, r, leg_iv(c["short"], spot, T, r))
        entry = credit
        max_profit = credit * 100 - 2 * n_legs * comm
    else:
        if trend == "flat":
            reasons.append(["R5", "Cheap premium but no trend: a debit spread needs a direction. No trade."])
            return out
        right = "C" if trend == "up" else "P"
        structure = "call_debit_spread" if right == "C" else "put_debit_spread"
        reasons.append(["R5", f"Buy premium with a {trend} trend -> {structure.replace('_', ' ')}."])
        side_opts = [o for o in (calls if right == "C" else puts) if liquid(o, cfg)]
        if not side_opts:
            reasons.append(["R6", "No liquid options on that side. No trade."])
            return out
        long = min(side_opts, key=lambda o: (abs(abs(leg_delta(o, spot, T, r)) - cfg["debit_long_delta"]), o["strike"]))
        tgt = long["strike"] + (cfg["debit_width"] if right == "C" else -cfg["debit_width"])
        wings = [o for o in side_opts if (o["strike"] >= tgt - 1e-9 if right == "C" else o["strike"] <= tgt + 1e-9)]
        if not wings:
            reasons.append(["R6", f"No liquid short leg ${cfg['debit_width']:g} away. No trade."])
            return out
        short = min(wings, key=lambda o: abs(o["strike"] - tgt))
        width = abs(short["strike"] - long["strike"])
        bought, sold = fill_price(long, "buy", cfg), fill_price(short, "sell", cfg)
        assert bought is not None and sold is not None
        debit = bought - sold
        legs = [_leg(long, "buy", spot, T, r), _leg(short, "sell", spot, T, r)]
        reasons.append(["R6", f"Buy {long['strike']:g}{right} / sell {short['strike']:g}{right}, ${width:g} wide."])
        if debit <= 0 or debit > cfg["max_debit_frac"] * width:
            reasons.append(["R7", f"Debit ${debit:.2f} is above {cfg['max_debit_frac']:.0%} of width. No trade."])
            return out
        reasons.append(["R7", f"Debit after slippage ${debit:.2f} = {debit / width:.0%} of width (cap {cfg['max_debit_frac']:.0%})."])
        max_loss = debit * 100 + 4 * comm
        collateral = debit * 100 + 2 * comm
        breakeven = long["strike"] + debit if right == "C" else long["strike"] - debit
        p_above = px.prob_above(spot, breakeven, T, r, leg_iv(long, spot, T, r))
        pop = p_above if right == "C" else 1 - p_above
        entry = -debit
        max_profit = (width - debit) * 100 - 4 * comm

    contracts = _size(max_loss, collateral, equity, cash, risk_frac)
    if contracts < 1:
        reasons.append(["R8", f"Max loss ${max_loss:,.2f} per contract is more than {risk_frac:.0%} of equity (${risk_frac * equity:,.2f}). No trade."])
        return out
    reasons.append(["R8", f"{contracts} contract(s): max loss ${max_loss * contracts:,.2f} = {max_loss * contracts / equity:.0%} of equity (limit {risk_frac:.0%})."])
    short_legs = [l for l in legs if l["side"] == "sell"]
    if entry > 0:
        be = [round(l["strike"] - entry, 2) if l["right"] == "P" else round(l["strike"] + entry, 2) for l in short_legs]
    else:
        lng = next(l for l in legs if l["side"] == "buy")
        be = [round(lng["strike"] - entry, 2) if lng["right"] == "C" else round(lng["strike"] + entry, 2)]
    out["metrics"].update({"breakeven": be, "reward_to_risk": round(max_profit / max_loss, 2) if max_loss > 0 else None})
    out.update({"action": "open", "structure": structure, "expiry": expiry.isoformat(), "legs": legs,
                "contracts": contracts, "entry_per_share": round(entry, 4), "width": width,
                "max_loss": round(max_loss * contracts, 2), "max_profit": round(max_profit * contracts, 2),
                "pop": round(pop, 4)})
    return out


def close_value(pos: dict[str, Any], quotes: Mapping[str, Quote], spot: float, cfg: dict[str, Any]) -> tuple[float, bool]:
    """Per-share cash to close (positive = we pay); True if a missing quote was replaced by intrinsic."""
    total, approx = 0.0, False
    for leg in pos["legs"]:
        q = quotes.get(leg["symbol"])
        side = "buy" if leg["side"] == "sell" else "sell"
        p = fill_price(q, side, cfg) if q else None
        if p is None:
            p, approx = px.intrinsic(spot, leg["strike"], leg["right"]), True
        total += p if leg["side"] == "sell" else -p
    return total, approx


def decide_exit(pos: dict[str, Any], snap: Snapshot, today: dt.date, cfg: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    quotes = {o["symbol"]: o for o in snap["options"]}
    spot = snap["spot"]
    expiry = dt.date.fromisoformat(pos["expiry"])
    dte = (expiry - today).days
    cost, approx = close_value(pos, quotes, spot, cfg)
    entry = pos["entry_per_share"]
    info = {"close_cost_per_share": round(cost, 4), "approx": approx, "dte": dte}
    if dte <= 0:
        return True, ["R9", "Expiry day: close at today's quotes instead of holding into the close."], info
    is_credit_trade = entry > 0
    if is_credit_trade:
        if cost >= entry * cfg["stop_loss_mult"]:
            return True, ["R10", f"Stop: costs ${cost:.2f} to close vs ${entry:.2f} credit (limit {cfg['stop_loss_mult']:.1f}x)."], info
        if cost <= entry * (1 - cfg["take_profit_frac"]):
            return True, ["R11", f"Take profit: ${cost:.2f} to close keeps {1 - cost / entry:.0%} of the ${entry:.2f} credit."], info
    else:
        debit, value = -entry, -cost
        if value <= debit * (1 - cfg["debit_stop"]):
            return True, ["R10", f"Stop: worth ${value:.2f} vs ${debit:.2f} paid."], info
        if value >= debit * (1 + cfg["debit_take_profit"]):
            return True, ["R11", f"Take profit: worth ${value:.2f} vs ${debit:.2f} paid."], info
    if dte <= cfg["gamma_exit_dte"]:
        shorts = [l["strike"] for l in pos["legs"] if l["side"] == "sell"]
        near = [k for k in shorts if abs(spot - k) / spot <= cfg["gamma_exit_buffer"]
                or any(l["strike"] == k and px.intrinsic(spot, k, l["right"]) > 0 for l in pos["legs"] if l["side"] == "sell")]
        if near:
            return True, ["R12", f"{dte} day left and a short strike (${near[0]:g}) is within {cfg['gamma_exit_buffer']:.0%} of ${spot:.2f}: close."], info
    return False, ["R13", f"Hold: ${cost:.2f} to close vs entry ${abs(entry):.2f}; {dte} days left."], info
