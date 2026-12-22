"""Alpaca paper account: market data and paper orders (paper-api only; it cannot touch real money).

Auth: Alpaca wants two headers. The Secret Key is never in this code or on disk: in the cloud
environment the network proxy adds it to every request (a saved network secret), so the code sends
a placeholder. The Key ID (not secret on its own) comes from $APCA_API_KEY_ID or state/alpaca_key_id;
if neither exists a placeholder is sent too, for a Key ID saved as a network secret.
Run outside the cloud: export APCA_API_KEY_ID and APCA_API_SECRET_KEY.
"""
import datetime as dt
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TRADE = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
ET = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class AlpacaError(Exception):
    def __init__(self, status, body, url):
        super().__init__(f"HTTP {status} from {url.split('?')[0]}: {str(body)[:300]}")
        self.status, self.body = status, body


def _key_id(state_dir=None):
    if os.environ.get("APCA_API_KEY_ID"):
        return os.environ["APCA_API_KEY_ID"]
    p = os.path.join(HERE, "state", "alpaca_key_id")  # one key file for every sleeve
    if os.path.exists(p):
        return open(p).read().strip()
    return "proxy-injected"


def _log_call(method, url, start, ok, attempts, error=""):
    try:
        from ops import metrics
        metrics.log_api(method, url, time.monotonic() - start, ok, attempts, error)
    except Exception:  # a metric must never stop a trade
        pass


def request(method, url, params=None, body=None, state_dir=None, timeout=30, retries=2):
    """One API call with retries; its total time (retries included) and result go to the guardrail log."""
    start, tries = time.monotonic(), [0]
    try:
        out = _request(method, url, params, body, state_dir, timeout, retries, tries)
    except Exception as e:
        _log_call(method, url, start, False, tries[0], e)
        raise
    _log_call(method, url, start, True, tries[0])
    return out


def _request(method, url, params, body, state_dir, timeout, retries, tries):
    host = url.split("/")[2]
    if host not in ("paper-api.alpaca.markets", "data.alpaca.markets"):  # hard limit 1: paper only
        raise ValueError(f"refusing to call {host}: only the paper trading and data hosts are allowed")
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {"APCA-API-KEY-ID": _key_id(state_dir),
               "APCA-API-SECRET-KEY": os.environ.get("APCA_API_SECRET_KEY", "proxy-injected"),
               "Accept": "application/json", "User-Agent": "ant-paper-agent"}
    data = None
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


def _paged(url, params, key, state_dir=None):
    """Follows next_page_token. A dict answer (keyed by symbol) is merged, a list is concatenated."""
    out, token = None, None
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


# ---------------------------------------------------------------- account and calendar
def account(state_dir=None):
    return request("GET", TRADE + "/v2/account", state_dir=state_dir)


def clock(state_dir=None):
    return request("GET", TRADE + "/v2/clock", state_dir=state_dir)


def contracts(symbol, exp_gte, exp_lte, state_dir=None):
    return _paged(TRADE + "/v2/options/contracts",
                  {"underlying_symbols": symbol, "expiration_date_gte": exp_gte, "expiration_date_lte": exp_lte,
                   "limit": 1000}, "option_contracts", state_dir)


# ---------------------------------------------------------------- market data
def _et(ts):
    """Alpaca RFC3339 (UTC, nanoseconds) -> naive Eastern datetime."""
    if not ts:
        return None
    s = ts.replace("Z", "+00:00")
    if "." in s:  # trim nanoseconds to microseconds
        head, frac = s.split(".", 1)
        digits = "".join(ch for ch in frac if ch.isdigit())
        tz = frac[len(digits):]
        s = f"{head}.{digits[:6]}{tz}"
    return dt.datetime.fromisoformat(s).astimezone(ET).replace(tzinfo=None)


def stock_snapshot(symbol, state_dir=None):
    return request("GET", f"{DATA}/v2/stocks/{symbol}/snapshot", {"feed": "iex"}, state_dir=state_dir)


def daily_closes(symbol, days=60, state_dir=None):
    start = (dt.date.today() - dt.timedelta(days=days * 2)).isoformat()
    for feed in ("sip", "iex"):  # free plans may read SIP history older than 15 minutes; else IEX
        try:
            bars = _paged(f"{DATA}/v2/stocks/{symbol}/bars",
                          {"timeframe": "1Day", "start": start, "limit": 1000, "adjustment": "raw", "feed": feed},
                          "bars", state_dir)
            if bars:
                return [{"date": _et(b["t"]).date().isoformat() if "T" in b["t"] else b["t"][:10], "close": b["c"]}
                        for b in bars], feed
        except AlpacaError:
            continue
    return [], None


def option_snapshots(symbol, exp_gte, exp_lte, feed="indicative", state_dir=None):
    return _paged(f"{DATA}/v1beta1/options/snapshots/{symbol}",
                  {"feed": feed, "expiration_date_gte": exp_gte, "expiration_date_lte": exp_lte, "limit": 1000},
                  "snapshots", state_dir)


def build_snapshot(symbol, today, cfg, state_dir=None):
    """Fetch everything the rules need and return (snap, history, raw) in the same shape as data.parse_chain."""
    exp_gte = (today + dt.timedelta(days=cfg.get("fetch_min_dte", 1))).isoformat()
    exp_lte = (today + dt.timedelta(days=cfg["max_dte"] + 3)).isoformat()
    snaps = option_snapshots(symbol, exp_gte, exp_lte, state_dir=state_dir)
    stock = stock_snapshot(symbol, state_dir=state_dir)
    hist, hist_feed = daily_closes(symbol, state_dir=state_dir)
    snap, hist = parse_snapshot(symbol, today, snaps, stock, hist, hist_feed)
    return snap, hist, {"option_snapshots": snaps, "stock_snapshot": stock, "bars": hist}


def parse_snapshot(symbol, today, snaps, stock, hist, hist_feed):
    """Raw Alpaca replies to (snapshot, history). No network, so saved days replay exactly (ops/experiment.py)."""
    from .data import OCC
    options, latest = [], None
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
    # today's partial bar must not count as a close
    hist = [h for h in hist if h["date"] < (asof.date().isoformat() if asof else today.isoformat())]
    return snap, hist


# ---------------------------------------------------------------- orders
def _fmt(x):
    return f"{x:.2f}"


def submit_mleg(legs, qty, net_price, client_order_id, state_dir=None):
    """legs: [{symbol, side ('buy'/'sell'), intent ('open'/'close')}]. net_price > 0 = credit received.
    Alpaca's sign is the reverse: a positive limit is a debit paid, a negative limit a credit received."""
    body = {"order_class": "mleg", "qty": str(int(qty)), "type": "limit", "time_in_force": "day",
            "limit_price": _fmt(-net_price), "client_order_id": client_order_id,
            "legs": [{"symbol": l["symbol"], "ratio_qty": "1", "side": l["side"],
                      "position_intent": f"{l['side']}_to_{l['intent']}"} for l in legs]}
    return request("POST", TRADE + "/v2/orders", body=body, state_dir=state_dir)


def replace_price(order_id, net_price, state_dir=None):
    return request("PATCH", f"{TRADE}/v2/orders/{order_id}", body={"limit_price": _fmt(-net_price)}, state_dir=state_dir)


def get_order(order_id, state_dir=None):
    return request("GET", f"{TRADE}/v2/orders/{order_id}", {"nested": "true"}, state_dir=state_dir)


def cancel_order(order_id, state_dir=None):
    try:
        return request("DELETE", f"{TRADE}/v2/orders/{order_id}", state_dir=state_dir)
    except AlpacaError as e:
        if e.status in (404, 422):  # already filled, cancelled or done
            return None
        raise


def positions(state_dir=None):
    return request("GET", TRADE + "/v2/positions", state_dir=state_dir)


def leg_fills(order):
    """{symbol: average fill price} for each leg of a filled order."""
    out = {}
    for l in order.get("legs") or []:
        if l.get("filled_avg_price") is not None:
            out[l["symbol"]] = float(l["filled_avg_price"])
    return out
