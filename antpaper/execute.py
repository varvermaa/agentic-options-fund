"""R16: one multi-leg limit order per trade, stepped from the model price toward a fill; cancelled if none."""
import math
import time
from collections.abc import Callable, Mapping
from typing import Any

from . import alpaca
from .contract import Quote
from .strategy import mid

EXIT_TICK_PAST_NATURAL = 0.05


def net_at(legs: list[dict[str, Any]], quotes: Mapping[str, Quote], frac: float) -> float | None:
    """Net per share at a given slippage fraction; > 0 means a credit received."""
    net = 0.0
    for l in legs:
        q = quotes[l["symbol"]]
        m, spr = mid(q), q["ask"] - q["bid"]
        if m is None:
            return None
        net += (m - frac * spr) if l["side"] == "sell" else -(m + frac * spr)
    return net


def _to_cent_toward_a_fill(net: float) -> float:
    """Take a smaller credit, pay a bigger debit."""
    return math.floor(net * 100 + 1e-6) / 100 if net > 0 else -math.ceil(-net * 100 - 1e-6) / 100


def price_ladder(legs: list[dict[str, Any]], quotes: Mapping[str, Quote], cfg: dict[str, Any], closing: bool) -> list[float]:
    nets = [net_at(legs, quotes, f) for f in cfg["chase_fracs"]]
    steps = [n for n in nets if n is not None]
    if len(steps) < len(nets):
        return []
    if closing:
        steps += [steps[-1] - EXIT_TICK_PAST_NATURAL * (i + 1) for i in range(cfg["exit_extra_ticks"])]
    out: list[float] = []
    for step in steps:
        p = _to_cent_toward_a_fill(step)
        if not out or p != out[-1]:
            out.append(p)
    return out


def _filled(order: dict[str, Any], legs: list[dict[str, Any]], ladder: list[float], tries: list[dict[str, Any]]) -> dict[str, Any]:
    fills = alpaca.leg_fills(order)
    net = sum(fills[l["symbol"]] * (1 if l["side"] == "sell" else -1) for l in legs)
    return {"status": "filled", "order_id": order["id"], "fills": fills, "net": round(net, 4),
            "filled_at": order.get("filled_at"), "ladder": ladder, "tries": tries}


def execute(legs: list[dict[str, Any]], qty: int, quotes: Mapping[str, Quote], cfg: dict[str, Any], closing: bool, client_id: str,
            state_dir: str | None = None, sleep: Callable[[float], object] = time.sleep, log: Callable[..., object] = print) -> dict[str, Any]:
    """legs: {symbol, side} as they should trade now. Returns a dict with status filled/unfilled/error."""
    intent = "close" if closing else "open"
    ladder = price_ladder(legs, quotes, cfg, closing)
    if not ladder:
        return {"status": "error", "error": "a leg has no two-sided quote", "ladder": []}
    tagged = [{**l, "intent": intent} for l in legs]
    tries: list[dict[str, Any]] = []
    oid: str | None = None
    for i, price in enumerate(ladder):
        try:
            if oid is None:
                order = alpaca.submit_mleg(tagged, qty, price, f"{client_id}-{i}", state_dir)
            else:
                try:
                    order = alpaca.replace_price(oid, price, state_dir)
                except alpaca.AlpacaError:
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
        filled_while_cancelling = order.get("status") == "filled"
        if filled_while_cancelling:
            return _filled(order, legs, ladder, tries)
        return {"status": "unfilled", "order_status": order.get("status"), "ladder": ladder, "tries": tries}
    return {"status": "unfilled", "ladder": ladder, "tries": tries}
