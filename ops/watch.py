#!/usr/bin/env python3
"""Watch-only exit check of the paper account: `python3 ops/watch.py` prints one JSON object and can send the broker nothing but GET."""
import datetime as dt
import http.client
import json
import os
import re
import sys
from typing import Any, TypedDict, cast

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import run_desk
from antpaper import alpaca, vrp
from antpaper.contract import Spread
from ops import test_trade


class Due(TypedDict):
    ticker: str
    rule: str
    why: str
    short_symbol: str
    long_symbol: str
    contracts: int


class Watch(TypedDict):
    market_open: bool
    spreads: int
    due: list[Due]
    alarms: list[str]


def allow_only_get() -> None:
    """Every HTTP request of this process passes through putrequest, so nothing else can leave it."""
    send = http.client.HTTPConnection.putrequest

    def get_only(connection: http.client.HTTPConnection, method: str, *args: Any, **kwargs: Any) -> None:
        if method != "GET":
            raise PermissionError(f"the exit watcher refuses to send {method}")
        send(connection, method, *args, **kwargs)

    http.client.HTTPConnection.putrequest = get_only  # type: ignore[assignment,method-assign]


def watch() -> Watch:
    cfg, today = run_desk.cfg_load(), dt.datetime.now(run_desk.ET).date()
    market_open = bool(alpaca.clock().get("is_open"))
    positions = alpaca.positions()
    managed, alarms = run_desk.managed_book(positions, cfg)
    spreads = [*managed, *cast("list[Spread]", test_trade.open_spreads(positions))]
    due: list[Due] = []
    if market_open and spreads:
        quotes = run_desk.leg_quotes([symbol for s in spreads for symbol in (s["short_symbol"], s["long_symbol"])])
        for s in spreads:
            signal = vrp.exit_signal(s, quotes, today, cfg)
            if signal:
                due.append({"ticker": s["ticker"], "rule": signal[0], "why": signal[1], "short_symbol": s["short_symbol"],
                            "long_symbol": s["long_symbol"], "contracts": s["contracts"]})
            elif vrp.exit_mids(s, quotes) is None:
                alarms.append(f"{s['ticker']} {s['short_symbol']} / {s['long_symbol']}: no two-sided quote, stop cannot be checked")
    return {"market_open": market_open, "spreads": len(spreads), "due": due, "alarms": alarms}


def refusal(error: alpaca.AlpacaError) -> str:
    """One readable line, since Alpaca can answer with a whole web page."""
    if error.status in (401, 403):
        return f"Alpaca refused the keys (HTTP {error.status}): check that the key id and secret are a matching pair from the paper account"
    return " ".join(re.sub(r"<[^>]*>", " ", str(error)).split())


if __name__ == "__main__":
    allow_only_get()
    try:
        print(json.dumps(watch()))
    except alpaca.AlpacaError as problem:
        sys.exit(refusal(problem))
