"""R16: one multi-leg limit order per trade, stepped from the model price toward a fill; cancelled if none."""
import datetime as dt
import math
import time
from collections.abc import Callable, Mapping
from typing import Any

from contracts.contract import Quote
from trading import alpaca
from trading.strategy import mid
from trading.vrp import parse_occ

EXIT_TICK_PAST_NATURAL = 0.05
EXIT_BELOW_INTRINSIC = 0.05
OUR_EXITS = ("DESK-X-", "AWS-X-", "TEST-X-")
STALE_AFTER = dt.timedelta(minutes=5)
NOT_OPEN = ("filled", "canceled", "expired", "rejected", "replaced")
CLOSE_OPEN = "a closing order is already open"
ALREADY_CLOSED = "already closed: the account no longer holds both legs"
CANCEL_CHECKS = 5


def first_client_id(order: dict[str, Any], known: Mapping[str, dict[str, Any]] | None = None) -> str:
    """A replaced order can lose its client id, so the first order of its chain names who sent it."""
    while order.get("replaces"):
        order = (known or {}).get(order["replaces"]) or alpaca.get_order(order["replaces"])
    return str(order.get("client_order_id") or "")


def _our_stale_exit(order: dict[str, Any]) -> bool:
    sent = order.get("submitted_at") or order.get("created_at")
    return bool(sent) and dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(str(sent)) > STALE_AFTER and first_client_id(order).startswith(OUR_EXITS)


def _cancelled(order_id: str) -> bool:
    alpaca.cancel_order(order_id)
    for _ in range(CANCEL_CHECKS):
        status = alpaca.get_order(order_id).get("status")
        if status != "pending_cancel":
            return bool(status == "canceled")
        time.sleep(1)
    return False


def closable(short: str, long: str, contracts: int) -> tuple[int, str]:
    """(contracts that may be closed now, why none); an open order on a leg blocks unless it is our own stale exit, cancelled first."""
    legs = {short, long}
    touching = [o for o in alpaca.open_orders() if o["status"] not in NOT_OPEN and legs & {l.get("symbol") for l in (o, *(o.get("legs") or []))}]
    blocked = not all(_our_stale_exit(o) for o in touching) or not all(_cancelled(o["id"]) for o in touching)
    held = {p["symbol"]: int(float(p["qty"])) for p in alpaca.positions()}
    n = max(0, min(contracts, -held.get(short, 0), held.get(long, 0)))
    if not n:
        return 0, ALREADY_CLOSED
    return (0, CLOSE_OPEN) if blocked else (n, "")


def contracts_to_close(short: str, long: str, contracts: int) -> int:
    """How many contracts may be closed now."""
    return closable(short, long, contracts)[0]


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


def _stock_price(ticker: str, state_dir: str | None) -> float | None:
    try:
        return float(alpaca.stock_snapshot(ticker, state_dir)["latestTrade"]["p"]) or None
    except (alpaca.AlpacaError, OSError, ValueError, KeyError, TypeError):
        return None


def _intrinsic(option: dict[str, Any], spot: float) -> float:
    return float(max(0.0, spot - option["strike"] if option["right"] == "C" else option["strike"] - spot))


def lowest_exit_net(legs: list[dict[str, Any]], state_dir: str | None = None) -> float:
    """A vertical never closes for more than its width, nor, before expiry day, far under a positive intrinsic value."""
    by_side = {l["side"]: parse_occ(l["symbol"]) for l in legs}
    sold, bought = by_side.get("sell"), by_side.get("buy")
    if len(legs) != 2 or not sold or not bought or any(sold[k] != bought[k] for k in ("root", "expiry", "right")):
        return -math.inf
    lowest = -abs(sold["strike"] - bought["strike"])
    if dt.datetime.now(alpaca.ET).date() < sold["expiry"] and (spot := _stock_price(sold["root"], state_dir)) is not None:
        intrinsic = _intrinsic(sold, spot) - _intrinsic(bought, spot)
        if intrinsic > 0:
            lowest = intrinsic - EXIT_BELOW_INTRINSIC
    return math.ceil(lowest * 100 - 1e-6) / 100


def price_ladder(legs: list[dict[str, Any]], quotes: Mapping[str, Quote], cfg: dict[str, Any], closing: bool,
                 lowest: float = -math.inf) -> list[float]:
    nets = [net_at(legs, quotes, f) for f in cfg["chase_fracs"]]
    steps = [n for n in nets if n is not None]
    if len(steps) < len(nets):
        return []
    if closing:
        steps += [steps[-1] - EXIT_TICK_PAST_NATURAL * (i + 1) for i in range(cfg["exit_extra_ticks"])]
    out: list[float] = []
    for step in steps:
        p = max(_to_cent_toward_a_fill(step), lowest)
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
    ladder = price_ladder(legs, quotes, cfg, closing, lowest_exit_net(legs, state_dir) if closing else -math.inf)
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
