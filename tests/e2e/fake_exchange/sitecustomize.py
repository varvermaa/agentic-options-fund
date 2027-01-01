"""Loaded by every Python process the end-to-end tests start: answers Alpaca's URLs from one JSON file and never sleeps."""

import datetime as dt
import io
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, SupportsIndex

BOOK = Path(os.environ["FAKE_EXCHANGE_BOOK"])
SIGN = {"buy": 1, "sell": -1}


def mid(quote: dict[str, float]) -> float:
    return round((quote["bp"] + quote["ap"]) / 2, 4)


def option_quote(book: dict[str, Any], symbol: str) -> dict[str, float]:
    chains = [t["options"] for t in book["tickers"].values()]
    return next(chain[symbol]["latestQuote"] for chain in chains if symbol in chain)


def add_position(book: dict[str, Any], symbol: str, quantity: int, price: float) -> None:
    held = next((p for p in book["positions"] if p["symbol"] == symbol), None)
    if held is None:
        book["positions"].append({"asset_class": "us_option", "symbol": symbol, "qty": str(quantity), "avg_entry_price": str(price), "market_value": "0"})
        return
    held["qty"] = str(int(float(held["qty"])) + quantity)
    book["positions"] = [p for p in book["positions"] if float(p["qty"])]


def fill(book: dict[str, Any], order: dict[str, Any]) -> None:
    order["status"], order["filled_qty"], order["filled_at"] = "filled", order["qty"], "2026-12-22T20:40:00Z"
    order["filled_avg_price"] = order["limit_price"]
    for leg in order["legs"]:
        leg["filled_avg_price"] = str(mid(option_quote(book, leg["symbol"])))
        add_position(book, leg["symbol"], SIGN[leg["side"]] * int(order["qty"]), float(leg["filled_avg_price"]))


def fill_stock_by_dollars(book: dict[str, Any], order: dict[str, Any]) -> None:
    dollars, price = float(order["notional"]), book["tickers"][order["symbol"]]["trade"]["p"]
    held = next(p for p in book["positions"] if p["symbol"] == order["symbol"])
    held["qty"] = str(float(held["qty"]) + dollars / price)
    held["market_value"] = str(float(held["market_value"]) + dollars)
    for money in ("cash", "buying_power"):
        book["account"][money] = str(float(book["account"][money]) - dollars)
    order.update(status="filled", filled_qty=str(dollars / price), filled_avg_price=str(price))


def new_order(book: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    order = {"legs": [], "filled_avg_price": None, "filled_qty": "0", **body, "id": f"order-{len(book['orders'])}", "status": "new"}
    book["orders"].append(order)
    return order


def orders_route(book: dict[str, Any], method: str, order_id: str, body: dict[str, Any]) -> Any:
    if method == "POST":
        return new_order(book, body)
    if not order_id:
        return book["orders"]
    order = next(o for o in book["orders"] if o["id"] == order_id)
    if method == "PATCH":
        order["status"] = "replaced"
        return new_order(book, {**{k: order[k] for k in ("qty", "legs", "client_order_id")}, **body})
    if method == "DELETE":
        order["status"] = "canceled" if order["status"] == "new" else order["status"]
    elif order["status"] == "new" and book["orders_fill"]:
        (fill if order["legs"] else fill_stock_by_dollars)(book, order)
    return order


def in_dates(options: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
    def expiry(symbol: str) -> str:
        digits = symbol[-15:-9]
        return f"20{digits[:2]}-{digits[2:4]}-{digits[4:]}"
    return {s: o for s, o in options.items() if query["expiration_date_gte"] <= expiry(s) <= query["expiration_date_lte"]}


def stamped(option: dict[str, Any]) -> dict[str, Any]:
    """The option with its quote timed "age" seconds ago (1 unless set); an age of None leaves the time out."""
    quote = dict(option.get("latestQuote") or {})
    age = quote.pop("age", 1)
    if quote and age is not None:
        quote["t"] = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=age)).isoformat()
    return {**option, "latestQuote": quote}


def data_route(book: dict[str, Any], path: str, query: dict[str, str]) -> Any:
    if path == "/v1beta1/options/snapshots":
        every_option = {s: o for t in book["tickers"].values() for s, o in t["options"].items()}
        return {"snapshots": {s: stamped(every_option[s]) for s in query["symbols"].split(",") if s in every_option}}
    if path == "/v1beta1/news":
        return {"news": book["news"]}
    parts = path.split("/")
    symbol = parts[-1] if "options" in parts else parts[3]
    ticker = book["tickers"].get(symbol)
    if ticker is None:
        raise LookupError(path)
    if "options" in parts:
        return {"snapshots": {s: stamped(o) for s, o in in_dates(ticker["options"], query).items()}}
    return {"bars": ticker["bars"]} if parts[-1] == "bars" else {"latestTrade": ticker["trade"]}


def answer(book: dict[str, Any], method: str, url: str, body: dict[str, Any]) -> Any:
    parsed = urllib.parse.urlparse(url)
    path, query = parsed.path, dict(urllib.parse.parse_qsl(parsed.query))
    if parsed.netloc == "data.alpaca.markets":
        return data_route(book, path, query)
    assert parsed.netloc == "paper-api.alpaca.markets", f"network call left the paper account: {url}"
    if path.startswith("/v2/orders"):
        return orders_route(book, method, path.removeprefix("/v2/orders").strip("/"), body)
    if path == "/v2/options/contracts":
        if book.get("contracts_down"):
            raise LookupError(path)
        listed: dict[str, Any] = {s: {} for t in query["underlying_symbols"].split(",") for s in [*book["tickers"].get(t, {}).get("options", {}), *book.get("unquoted", []),
                                                                                                     *book.get("lost", [])]}
        return {"option_contracts": [{"symbol": s, "open_interest": None if s in book.get("unquoted", []) else "12"} for s in in_dates(listed, query)]}
    return book[path.removeprefix("/v2/")]


def published_file(url: str) -> io.BytesIO:
    """The public page: the last published files, else a fresh page with no alerts."""
    if os.environ.get("PAGE_GONE"):
        raise urllib.error.URLError("the page cannot be reached")
    name, live = urllib.parse.unquote(urllib.parse.urlparse(url).path).lstrip("/") or "index.html", BOOK.with_name("live.zip")
    if live.exists():
        with zipfile.ZipFile(live) as page:
            if name in page.namelist():
                return io.BytesIO(page.read(name))
    elif name == "data.json":
        return io.BytesIO(json.dumps({"updated": dt.datetime.now(dt.UTC).isoformat(), "alerts": []}).encode())
    raise urllib.error.HTTPError(url, 404, "not published", None, io.BytesIO(b""))  # type: ignore[arg-type]


def fake_urlopen(request: urllib.request.Request | str, *_: Any, **__: Any) -> io.BytesIO:
    if isinstance(request, str):
        assert request.startswith("file://")
        return io.BytesIO(Path(urllib.request.url2pathname(request.removeprefix("file://"))).read_bytes())
    if request.get_method() == "PUT":
        assert urllib.parse.urlparse(request.full_url).netloc.endswith(".amazonaws.com") and isinstance(request.data, bytes)
        BOOK.with_name("upload.zip").write_bytes(request.data)
        return io.BytesIO(b"")
    if urllib.parse.urlparse(request.full_url).netloc.endswith(".amplifyapp.com"):
        assert request.get_method() == "GET"
        return published_file(request.full_url)
    before = BOOK.read_text()
    book = json.loads(before)
    assert request.data is None or isinstance(request.data, bytes)
    try:
        reply = answer(book, request.get_method(), request.full_url, json.loads(request.data or b"{}"))
    except LookupError:
        raise urllib.error.HTTPError(request.full_url, 404, "not listed", None, io.BytesIO(b"{}")) from None  # type: ignore[arg-type]
    after = json.dumps(book)
    if after != before:
        fresh = BOOK.with_name(f"exchange.{os.getpid()}.{threading.get_ident()}")
        fresh.write_text(after)
        fresh.replace(BOOK)
    return io.BytesIO(json.dumps(reply).encode())


def no_wait(_: SupportsIndex | float) -> None:
    return None


replacement: Callable[..., Any] = fake_urlopen
urllib.request.urlopen = replacement
time.sleep = no_wait
