#!/usr/bin/env python3
"""Read-only Alpaca lookups in one short line each, instead of connector calls.

python3 ops/market.py account | positions | orders
python3 ops/market.py quote <SYMBOL>...       stocks or option symbols
python3 ops/market.py news <TICKER>...        headlines of the last five days
"""

import datetime as dt
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from antpaper import alpaca, vrp
from ops import metrics

NEWS_DAYS, MAX_HEADLINES, MAX_ORDERS = 5, 20, 20


def account() -> list[str]:
    a = alpaca.account()
    return [f"equity {a['equity']}, last close {a.get('last_equity')}, cash {a.get('cash')}, buying power {a.get('buying_power')}"]


def positions() -> list[str]:
    return [f"{p['symbol']} qty {p['qty']} entry {p['avg_entry_price']} value {p['market_value']} P&L {p.get('unrealized_pl', '?')}" for p in alpaca.positions()]


def order_line(o: dict[str, Any]) -> str:
    legs = " / ".join(f"{leg['side']} {leg['symbol']}" for leg in o.get("legs") or []) or f"{o.get('side')} {o.get('symbol')}"
    return f"{(o.get('submitted_at') or '')[:16]} {o['status']} x{o['qty']} {legs} limit {o.get('limit_price')} fill {o.get('filled_avg_price')} [{o.get('client_order_id')}]"


def orders() -> list[str]:
    return [order_line(o) for o in alpaca.request("GET", alpaca.TRADE + "/v2/orders", {"status": "all", "limit": MAX_ORDERS, "nested": "true"})]


def option_quotes(symbols: list[str]) -> list[str]:
    if not symbols:
        return []
    found = alpaca.request("GET", alpaca.DATA + "/v1beta1/options/snapshots", {"symbols": ",".join(symbols), "feed": "indicative"})["snapshots"]
    lines = []
    for symbol, s in found.items():
        q = s.get("latestQuote") or {}
        lines.append(f"{symbol} bid {q.get('bp')} ask {q.get('ap')} delta {(s.get('greeks') or {}).get('delta')} iv {s.get('impliedVolatility')}")
    return lines


def quote(symbols: list[str]) -> list[str]:
    options = [s for s in symbols if vrp.parse_occ(s)]
    stocks = [f"{s} {(alpaca.stock_snapshot(s).get('latestTrade') or {}).get('p')}" for s in symbols if s not in options]
    return stocks + option_quotes(options)


def news(tickers: list[str]) -> list[str]:
    start = (dt.datetime.now(dt.UTC) - dt.timedelta(days=NEWS_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = alpaca.request("GET", alpaca.DATA + "/v1beta1/news", {"symbols": ",".join(tickers), "start": start, "limit": MAX_HEADLINES})["news"]
    for t in tickers:
        metrics._write("news.jsonl", {"ticker": t.upper()})
    return [f"{n['created_at'][:16]} {n['headline']} ({n.get('source')}) {n.get('url', '')}" for n in items] or [f"no news in {NEWS_DAYS} days"]


def main(arguments: list[str]) -> None:
    match arguments:
        case ["account"]:
            lines = account()
        case ["positions"]:
            lines = positions()
        case ["orders"]:
            lines = orders()
        case ["quote", *symbols] if symbols:
            lines = quote(symbols)
        case ["news", *tickers] if tickers:
            lines = news(tickers)
        case _:
            sys.exit(__doc__)
    print("\n".join(lines) or "none")


if __name__ == "__main__":
    main(sys.argv[1:])
