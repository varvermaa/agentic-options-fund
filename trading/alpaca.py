"""Alpaca paper account only; the network proxy adds the secret key, so this code holds no secret."""
import contextlib
import datetime as dt
import json
import math
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any
from zoneinfo import ZoneInfo

from config.firm import COST_FUND
from trading.data import OCC

TRADE = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
ET = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACEHOLDER_THE_PROXY_REPLACES = "proxy-injected"
ASSET_ID = re.compile(r"[0-9a-f]{8}(-?[0-9a-f]{4}){3}-?[0-9a-f]{12}", re.IGNORECASE)


class AlpacaError(Exception):
    def __init__(self, status: int, body: object, url: str) -> None:
        super().__init__(f"HTTP {status} from {url.split('?')[0]}: {str(body)[:300]}")
        self.status, self.body = status, body


def _key_id(state_dir: str | None = None) -> str:
    if os.environ.get("APCA_API_KEY_ID"):
        return os.environ["APCA_API_KEY_ID"]
    key_file_shared_by_every_sleeve = os.path.join(HERE, "state", "alpaca_key_id")
    if os.path.exists(key_file_shared_by_every_sleeve):
        return open(key_file_shared_by_every_sleeve).read().strip()
    return PLACEHOLDER_THE_PROXY_REPLACES


def _log_call(method: str, url: str, start: float, ok: bool, attempts: int, error: object = "") -> None:
    a_metric_never_stops_a_trade = contextlib.suppress(Exception)
    with a_metric_never_stops_a_trade:
        from storage import logs
        logs.log_api(method, url, time.monotonic() - start, ok, attempts, error)


def request(method: str, url: str, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
            state_dir: str | None = None, timeout: float = 30, retries: int = 2) -> Any:
    """One API call; its total time (retries included) and result go to the guardrail log."""
    start, tries = time.monotonic(), [0]
    try:
        out = _request(method, url, params, body, state_dir, timeout, retries, tries)
    except Exception as e:
        _log_call(method, url, start, False, tries[0], e)
        raise
    _log_call(method, url, start, True, tries[0])
    return out


def refuse_to_sell_the_cost_fund(method: str, url: str, body: dict[str, Any] | None) -> None:
    """SGOV is money already spent; an asset id could name it, so only option positions may be closed by path."""
    parts = [p for p in urllib.parse.unquote(urllib.parse.urlsplit(url).path).split("/") if p]
    closes_positions = method.upper() == "DELETE" and parts[:2] == ["v2", "positions"]
    if closes_positions and not (len(parts) == 3 and OCC.match(parts[2])):
        raise ValueError(f"refusing {method} /{'/'.join(parts)}: it could sell {COST_FUND}, money already spent on operating costs")
    if method.upper() == "POST" and parts == ["v2", "orders"] and body:
        for order in (body, *(body.get("legs") or [])):
            symbol = str(order.get("symbol") or "").strip()
            sells = str(order.get("side") or body.get("side") or "").lower() == "sell"
            if sells and (symbol.upper() == COST_FUND or ASSET_ID.fullmatch(symbol)):
                raise ValueError(f"refusing to sell {symbol}: {COST_FUND} is money already spent on operating costs")


def refuse_changes_from_a_development_copy(method: str, host: str) -> None:
    """A git worktree shares the live paper account, so only the live checkout may change broker orders."""
    is_git_worktree = os.path.isfile(os.path.join(HERE, ".git"))
    if is_git_worktree and method.upper() != "GET" and host == urllib.parse.urlsplit(TRADE).netloc:
        raise ValueError(f"refusing {method} on {host}: this is a development copy, and only the live checkout may change broker orders")


def _request(method: str, url: str, params: dict[str, Any] | None, body: dict[str, Any] | None,
             state_dir: str | None, timeout: float, retries: int, tries: list[int]) -> Any:
    host = url.split("/")[2]
    paper_only_hard_limit_hosts = ("paper-api.alpaca.markets", "data.alpaca.markets")
    if host not in paper_only_hard_limit_hosts:
        raise ValueError(f"refusing to call {host}: only the paper trading and data hosts are allowed")
    refuse_to_sell_the_cost_fund(method, url, body)
    refuse_changes_from_a_development_copy(method, host)
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {"APCA-API-KEY-ID": _key_id(state_dir),
               "APCA-API-SECRET-KEY": os.environ.get("APCA_API_SECRET_KEY", PLACEHOLDER_THE_PROXY_REPLACES),
               "Accept": "application/json", "User-Agent": "ant-paper-agent"}
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    for attempt in range(retries + 1):
        tries[0] = attempt + 1
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                txt = r.read().decode() or "null"
                return json.loads(txt)
        except urllib.error.HTTPError as e:
            txt = e.read().decode(errors="replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            try:
                txt = json.loads(txt)
            except ValueError:
                pass
            raise AlpacaError(e.code, txt, url) from None
        except urllib.error.URLError:
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise


def _paged(url: str, params: dict[str, Any], key: str, state_dir: str | None = None) -> Any:
    """Follows next_page_token. A dict answer (keyed by symbol) is merged, a list is concatenated."""
    out: Any = None
    token = None
    for _ in range(200):
        j = request("GET", url, {**params, "page_token": token}, state_dir=state_dir) or {}
        part = j.get(key)
        if isinstance(part, dict):
            out = out if isinstance(out, dict) else {}
            for k, v in part.items():
                out[k] = out[k] + v if isinstance(v, list) and k in out else v
        elif part:
            out = (out or []) + part
        token = j.get("next_page_token")
        if not token:
            break
    return out if out is not None else ({} if key == "snapshots" else [])


def account(state_dir: str | None = None) -> Any:
    return request("GET", TRADE + "/v2/account", state_dir=state_dir)


def clock(state_dir: str | None = None) -> Any:
    return request("GET", TRADE + "/v2/clock", state_dir=state_dir)


def contracts(symbol: str, exp_gte: str, exp_lte: str, state_dir: str | None = None) -> Any:
    return _paged(TRADE + "/v2/options/contracts",
                  {"underlying_symbols": symbol, "expiration_date_gte": exp_gte, "expiration_date_lte": exp_lte,
                   "limit": 1000}, "option_contracts", state_dir)


def _et(ts: str | None) -> dt.datetime | None:
    """Alpaca RFC3339 (UTC, nanoseconds) -> naive Eastern datetime."""
    if not ts:
        return None
    s = ts.replace("Z", "+00:00")
    if "." in s:
        head, frac = s.split(".", 1)
        digits = "".join(ch for ch in frac if ch.isdigit())
        tz = frac[len(digits):]
        microseconds = digits[:6]
        s = f"{head}.{microseconds}{tz}"
    return dt.datetime.fromisoformat(s).astimezone(ET).replace(tzinfo=None)


def _bar_day(ts: str) -> str:
    eastern = _et(ts) if "T" in ts else None
    return eastern.date().isoformat() if eastern else ts[:10]


def stock_snapshot(symbol: str, state_dir: str | None = None) -> Any:
    return request("GET", f"{DATA}/v2/stocks/{symbol}/snapshot", {"feed": "iex"}, state_dir=state_dir)


def daily_closes(symbol: str, days: int = 60, state_dir: str | None = None, adjustment: str = "raw") -> tuple[list[dict[str, Any]], str | None]:
    start = (dt.date.today() - dt.timedelta(days=days * 2)).isoformat()
    sip_then_iex_for_free_plans = ("sip", "iex")
    for feed in sip_then_iex_for_free_plans:
        try:
            bars = _paged(f"{DATA}/v2/stocks/{symbol}/bars",
                          {"timeframe": "1Day", "start": start, "limit": 1000, "adjustment": adjustment, "feed": feed},
                          "bars", state_dir)
            if bars:
                return [{"date": _bar_day(b["t"]), "close": b["c"]} for b in bars], feed
        except AlpacaError:
            continue
    return [], None


def option_snapshots(symbol: str, exp_gte: str, exp_lte: str, feed: str = "indicative", state_dir: str | None = None) -> Any:
    return _paged(f"{DATA}/v1beta1/options/snapshots/{symbol}",
                  {"feed": feed, "expiration_date_gte": exp_gte, "expiration_date_lte": exp_lte, "limit": 1000},
                  "snapshots", state_dir)


def desk_fetch_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """The settings the desk's screen fetches with: it starts a week before the shortest expiry it may trade."""
    return {**cfg, "fetch_min_dte": max(1, cfg["min_dte"] - 7)}


def snapshot_expiries(today: dt.date, cfg: dict[str, Any]) -> tuple[str, str]:
    """(first, last) expiry date a snapshot asks for."""
    return (today + dt.timedelta(days=cfg.get("fetch_min_dte", 1))).isoformat(), (today + dt.timedelta(days=cfg["max_dte"] + 3)).isoformat()


def build_snapshot(symbol: str, today: dt.date, cfg: dict[str, Any], state_dir: str | None = None) -> tuple[Any, list[dict[str, Any]], dict[str, Any]]:
    """Fetch what the rules need: (snapshot shaped like data.parse_chain's, history, raw replies)."""
    exp_gte, exp_lte = snapshot_expiries(today, cfg)
    snaps = option_snapshots(symbol, exp_gte, exp_lte, state_dir=state_dir)
    stock = stock_snapshot(symbol, state_dir=state_dir)
    hist, hist_feed = daily_closes(symbol, state_dir=state_dir)
    snap, hist = parse_snapshot(symbol, today, snaps, stock, hist, hist_feed)
    return snap, hist, {"option_snapshots": snaps, "stock_snapshot": stock, "bars": hist}


def parse_snapshot(symbol: str, today: dt.date, snaps: dict[str, Any], stock: dict[str, Any], hist: list[dict[str, Any]],
                   hist_feed: str | None) -> tuple[Any, list[dict[str, Any]]]:
    """Raw Alpaca replies to (snapshot, history). No network, so saved days replay exactly."""
    from trading.data import OCC
    options: list[dict[str, Any]] = []
    latest: dt.datetime | None = None
    for sym, s in snaps.items():
        m = OCC.match(sym)
        if not m or m.group(1) != symbol:
            continue
        root, ymd, right, k = m.groups()
        q, g = s.get("latestQuote") or {}, s.get("greeks") or {}
        t = _et(q.get("t"))
        if t and (latest is None or t > latest):
            latest = t
        options.append({
            "symbol": sym, "expiry": dt.date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6])).isoformat(),
            "right": right, "strike": int(k) / 1000.0,
            "bid": float(q.get("bp") or 0.0), "ask": float(q.get("ap") or 0.0),
            "iv": s.get("impliedVolatility"), "delta": g.get("delta"), "gamma": g.get("gamma"),
            "theta": g.get("theta"), "vega": g.get("vega"), "open_interest": None,
            "volume": (s.get("dailyBar") or {}).get("v"), "last": (s.get("latestTrade") or {}).get("p"),
            "quote_time": t.isoformat(sep=" ", timespec="seconds") if t else None,
        })
    lt, pdb, db = stock.get("latestTrade") or {}, stock.get("prevDailyBar") or {}, stock.get("dailyBar") or {}
    spot = lt.get("p") or db.get("c") or pdb.get("c")
    stock_t = _et(lt.get("t"))
    asof = max([x for x in (latest, stock_t) if x], default=None)
    snap = {"symbol": symbol, "asof": asof.isoformat(sep=" ", timespec="minutes") if asof else None,
            "spot": spot, "prev_close": pdb.get("c"), "iv30": None, "options": options,
            "source": f"Alpaca: option quotes feed=indicative (derived from OPRA), stock feed=iex, history feed={hist_feed}"}
    partial_bar_day = asof.date().isoformat() if asof else today.isoformat()
    hist = [h for h in hist if h["date"] < partial_bar_day]
    return snap, hist


def _fmt(x: float) -> str:
    return f"{x:.2f}"


def submit_mleg(legs: list[dict[str, Any]], qty: int, net_price: float, client_order_id: str, state_dir: str | None = None) -> Any:
    """legs: {symbol, side buy|sell, intent open|close}; net_price > 0 is a credit, sent with Alpaca's reverse sign."""
    body = {"order_class": "mleg", "qty": str(int(qty)), "type": "limit", "time_in_force": "day",
            "limit_price": _fmt(-net_price), "client_order_id": client_order_id,
            "legs": [{"symbol": l["symbol"], "ratio_qty": "1", "side": l["side"],
                      "position_intent": f"{l['side']}_to_{l['intent']}"} for l in legs]}
    return request("POST", TRADE + "/v2/orders", body=body, state_dir=state_dir)


def replace_price(order_id: str, net_price: float, state_dir: str | None = None) -> Any:
    return request("PATCH", f"{TRADE}/v2/orders/{order_id}", body={"limit_price": _fmt(-net_price)}, state_dir=state_dir)


def get_order(order_id: str, state_dir: str | None = None) -> Any:
    return request("GET", f"{TRADE}/v2/orders/{order_id}", {"nested": "true"}, state_dir=state_dir)


def all_orders(state_dir: str | None = None, deadline: float = math.inf) -> list[dict[str, Any]]:
    """Every order on the account, oldest first with legs nested; raises rather than return only part of the list."""
    found: dict[str, dict[str, Any]] = {}
    after = None
    quick: dict[str, Any] = {} if deadline == math.inf else {"timeout": 10, "retries": 1}
    for _ in range(200):
        if time.monotonic() > deadline:
            raise TimeoutError("the order list took too long")
        page = request("GET", TRADE + "/v2/orders", {"status": "all", "limit": 500, "nested": "true", "direction": "asc", "after": after},
                       state_dir=state_dir, **quick)
        new = {o["id"]: o for o in page if o["id"] not in found}
        if not new:
            return list(found.values())
        found.update(new)
        after = page[-1].get("submitted_at")
    raise ValueError("the order list did not end within 200 pages")


def open_orders(state_dir: str | None = None) -> Any:
    return request("GET", TRADE + "/v2/orders", {"status": "open", "limit": 500, "nested": "true"}, state_dir=state_dir)


def cancel_order(order_id: str, state_dir: str | None = None) -> Any:
    try:
        return request("DELETE", f"{TRADE}/v2/orders/{order_id}", state_dir=state_dir)
    except AlpacaError as e:
        already_filled_cancelled_or_done = (404, 422)
        if e.status in already_filled_cancelled_or_done:
            return None
        raise


def positions(state_dir: str | None = None) -> Any:
    return request("GET", TRADE + "/v2/positions", state_dir=state_dir)


def leg_fills(order: dict[str, Any]) -> dict[str, float]:
    """{symbol: average fill price} for each leg of a filled order."""
    out = {}
    for l in order.get("legs") or []:
        if l.get("filled_avg_price") is not None:
            out[l["symbol"]] = float(l["filled_avg_price"])
    return out
