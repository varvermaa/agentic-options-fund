"""Paper ledger for a sleeve's book: fills, cash, marks and settlement. No real-money orders, ever.

With the Alpaca paper account connected, `fills` carries Alpaca's actual leg prices; offline
(tests, replays) the model fill is used: mid worsened by slippage_frac of the spread (R14).
"""
from . import pricing as px
from .strategy import fill_price, mid


def new_state(cfg, now_iso):
    return {"rules_version": cfg["rules_version"], "created": now_iso, "starting_cash": cfg["starting_cash"],
            "cash": cfg["starting_cash"], "inception": None, "positions": [], "closed": [], "daily": [],
            "events": [], "last_trade_date": None, "last_asof": None, "seq": 0}


def open_position(state, decision, snap, today, cfg, reasons, fills=None, execution=None):
    quotes = {o["symbol"]: o for o in snap["options"]}
    n, comm = decision["contracts"], cfg["commission_per_contract"]
    legs, net = [], 0.0
    for l in decision["legs"]:
        q = quotes[l["symbol"]]
        p = fills[l["symbol"]] if fills else fill_price(q, l["side"], cfg)
        legs.append({**l, "fill": p, "model_fill": fill_price(q, l["side"], cfg), "bid": q["bid"], "ask": q["ask"]})
        net += p if l["side"] == "sell" else -p
    commission = len(legs) * n * comm
    state["cash"] = round(state["cash"] + net * 100 * n - commission, 2)
    state["seq"] += 1
    pos = {"id": state["seq"], "opened": today.isoformat(), "opened_asof": snap["asof"], "spot_at_open": snap["spot"],
           "structure": decision["structure"], "expiry": decision["expiry"], "legs": legs, "contracts": n,
           "entry_per_share": round(net, 4), "width": decision["width"], "max_loss": decision["max_loss"],
           "max_profit": decision["max_profit"], "pop": decision["pop"], "commission_open": round(commission, 2),
           "rules_version": cfg["rules_version"], "open_reasons": reasons,
           "fill_source": "alpaca" if fills else "model", "execution": execution}
    if fills:  # risk at the actual price
        risk = (decision["width"] - net) if net > 0 else -net
        pos["max_loss"] = round(risk * 100 * n + 2 * commission, 2)
    state["positions"].append(pos)
    state["events"].append({"date": today.isoformat(), "type": "open", "id": pos["id"],
                            "text": f"Opened #{pos['id']} {pos['structure'].replace('_', ' ')} x{n}, "
                                    f"{'credit' if net > 0 else 'debit'} ${abs(net):.2f}/sh, expiry {pos['expiry']}"})
    return pos


def close_position(state, pos, snap, today, cfg, reason, settle_spot=None, fills=None, execution=None):
    """Close at today's quotes (buy back shorts, sell longs); or settle at intrinsic if settle_spot is given."""
    quotes = {o["symbol"]: o for o in snap["options"]} if snap else {}
    n, comm = pos["contracts"], cfg["commission_per_contract"]
    flow, legs_out = 0.0, []
    for l in pos["legs"]:
        side = "buy" if l["side"] == "sell" else "sell"
        if settle_spot is not None:
            p = px.intrinsic(settle_spot, l["strike"], l["right"])
        elif fills and l["symbol"] in fills:
            p = fills[l["symbol"]]
        else:
            q = quotes.get(l["symbol"])
            p = fill_price(q, side, cfg) if q else None
            if p is None:
                p = px.intrinsic(snap["spot"], l["strike"], l["right"])
        legs_out.append({"symbol": l["symbol"], "exit_fill": round(p, 4)})
        flow += p if side == "sell" else -p
    commission = 0.0 if settle_spot is not None else len(pos["legs"]) * n * comm
    state["cash"] = round(state["cash"] + flow * 100 * n - commission, 2)
    pnl = (pos["entry_per_share"] + flow) * 100 * n - pos["commission_open"] - commission
    done = {**pos, "closed": today.isoformat(), "closed_asof": snap["asof"] if snap else None,
            "spot_at_close": settle_spot if settle_spot is not None else snap["spot"],
            "exit_per_share": round(flow, 4), "exit_legs": legs_out, "commission_close": round(commission, 2),
            "pnl": round(pnl, 2), "won": pnl > 0, "close_reason": reason,
            "exit_fill_source": "settlement" if settle_spot is not None else ("alpaca" if fills else "model"),
            "exit_execution": execution}
    state["positions"] = [p for p in state["positions"] if p["id"] != pos["id"]]
    state["closed"].append(done)
    state["events"].append({"date": today.isoformat(), "type": "close", "id": pos["id"],
                            "text": f"Closed #{pos['id']} ({reason[0]}): P&L ${pnl:+,.2f}"})
    return done


def mark_position(pos, snap):
    """Value of the position at mid prices (long legs +, short legs -), in dollars."""
    quotes = {o["symbol"]: o for o in snap["options"]}
    total, legs = 0.0, []
    for l in pos["legs"]:
        q = quotes.get(l["symbol"])
        m = mid(q) if q else None
        if m is None:
            m = px.intrinsic(snap["spot"], l["strike"], l["right"])
        sign = 1 if l["side"] == "buy" else -1
        total += sign * m * 100 * pos["contracts"]
        legs.append({"symbol": l["symbol"], "mark": round(m, 4)})
    return round(total, 2), legs


def equity(state, snap):
    return round(state["cash"] + sum(mark_position(p, snap)[0] for p in state["positions"]), 2)
