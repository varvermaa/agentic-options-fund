"""R16 - order execution on the Alpaca paper account (deterministic price ladder).

One multi-leg limit order per trade. Start at the model price (mid worsened by slippage_frac of each
leg's spread, the same price the offline ledger assumes). If it has not filled after
`chase_wait_sec`, worsen the price one step along `chase_fracs`; the last step is the natural price
(sell at bid, buy at ask). An exit (closing order) may go `exit_extra_ticks` x $0.05 past natural.
Still unfilled after the last step: cancel. An unfilled entry means no trade today; an unfilled exit
keeps the position and the next run tries again.
"""
import math
import time

from . import alpaca
from .strategy import mid


def net_at(legs, quotes, frac):
    """Net per share at a given slippage fraction; > 0 means a credit received."""
    net = 0.0
    for l in legs:
        q = quotes[l["symbol"]]
        m, spr = mid(q), q["ask"] - q["bid"]
        if m is None:
            return None
        net += (m - frac * spr) if l["side"] == "sell" else -(m + frac * spr)
    return net


def price_ladder(legs, quotes, cfg, closing):
    steps = [net_at(legs, quotes, f) for f in cfg["chase_fracs"]]
    if None in steps:
        return []
    if closing:
        steps += [steps[-1] - 0.05 * (i + 1) for i in range(cfg["exit_extra_ticks"])]
    out = []
    for p in steps:  # round toward a fill, to the cent: take a smaller credit, pay a bigger debit
        p = math.floor(p * 100 + 1e-6) / 100 if p > 0 else -math.ceil(-p * 100 - 1e-6) / 100
        if not out or p != out[-1]:
            out.append(p)
    return out


def _filled(order, legs, ladder, tries):
    fills = alpaca.leg_fills(order)
    net = sum(fills[l["symbol"]] * (1 if l["side"] == "sell" else -1) for l in legs)
    return {"status": "filled", "order_id": order["id"], "fills": fills, "net": round(net, 4),
            "filled_at": order.get("filled_at"), "ladder": ladder, "tries": tries}


def execute(legs, qty, quotes, cfg, closing, client_id, state_dir=None, sleep=time.sleep, log=print):
    """legs: [{symbol, side}] as they should trade now. Returns a dict with status filled/unfilled/error."""
    intent = "close" if closing else "open"
    ladder = price_ladder(legs, quotes, cfg, closing)
    if not ladder:
        return {"status": "error", "error": "a leg has no two-sided quote", "ladder": []}
    tagged = [{**l, "intent": intent} for l in legs]
    tries, oid = [], None
    for i, price in enumerate(ladder):
        try:
            if oid is None:
                order = alpaca.submit_mleg(tagged, qty, price, f"{client_id}-{i}", state_dir)
            else:
                try:
                    order = alpaca.replace_price(oid, price, state_dir)  # a replace gets a new order id
                except alpaca.AlpacaError:  # replace refused: cancel, then send a fresh order
                    alpaca.cancel_order(oid, state_dir)
                    old = alpaca.get_order(oid, state_dir)
                    if old.get("status") == "filled":
                        return _filled(old, legs, ladder, tries)
                    order = alpaca.submit_mleg(tagged, qty, price, f"{client_id}-{i}", state_dir)
        except alpaca.AlpacaError as e:
            tries.append({"net": price, "error": str(e)})
            if oid is None:
                return {"status": "error", "error": str(e), "ladder": ladder, "tries": tries}
            break
        oid = order["id"]
        tries.append({"net": price, "order_id": oid})
        log(f"  R16 {'order' if i == 0 else 'step ' + str(i)}: {intent} x{qty} at net {price:+.2f} ({oid[:8]})")
        waited = 0
        while waited < cfg["chase_wait_sec"]:
            sleep(cfg["chase_poll_sec"])
            waited += cfg["chase_poll_sec"]
            order = alpaca.get_order(oid, state_dir)
            st = order.get("status")
            if st == "filled":
                res = _filled(order, legs, ladder, tries)
                log(f"  R16 filled at net {res['net']:+.4f}")
                return res
            if st in ("canceled", "expired", "rejected", "done_for_day"):
                return {"status": "unfilled", "order_status": st, "reject_reason": order.get("reject_reason"),
                        "ladder": ladder, "tries": tries}
    if oid:
        alpaca.cancel_order(oid, state_dir)
        order = alpaca.get_order(oid, state_dir)
        if order.get("status") == "filled":  # filled while cancelling
            return _filled(order, legs, ladder, tries)
        return {"status": "unfilled", "order_status": order.get("status"), "ladder": ladder, "tries": tries}
    return {"status": "unfilled", "ladder": ladder, "tries": tries}
