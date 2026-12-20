"""Chain parsing (Cboe-format files, OCC symbols) and history helpers; live quotes come from antpaper/alpaca.py.

Original source: Cboe delayed quotes (free, no key, ~15 minutes delayed).

Chain:   https://cdn-api.cboe.com/api/global/delayed_quotes/options/<SYM>.json
History: https://cdn-api.cboe.com/api/global/delayed_quotes/charts/historical/<SYM>.json
Every raw answer is saved under state/raw/ so each decision can be re-run exactly.

Note (2026-12-20): Cboe blocks cloud machines with a Cloudflare bot wall (docs/lessons/L06-cboe-blocked.md). Live
runs use the paper broker's API instead; this parser still reads Cboe chain files given with --chain.
"""
import datetime as dt
import gzip
import json
import os
import re
import ssl
import urllib.request

CHAIN_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{sym}.json"
HIST_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/charts/historical/{sym}.json"
OCC = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")


def http_json(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research script)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
        return json.loads(r.read().decode("utf-8"))


def save_raw(obj, state_dir, kind, stamp):
    d = os.path.join(state_dir, "raw")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{stamp}_{kind}.json.gz")
    with gzip.open(path, "wt") as f:
        json.dump(obj, f)
    return path


def load_raw(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as f:
        return json.load(f)


def _num(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_ts(ts):
    """Cboe timestamps are US Eastern wall-clock time, e.g. '2026-12-18 16:15:03'."""
    if not ts:
        return None
    s = str(ts).replace("T", " ").replace("Z", "").split(".")[0].strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def parse_chain(raw, symbol):
    d = raw.get("data", raw) if isinstance(raw, dict) else {}
    asof = _parse_ts(raw.get("timestamp") or d.get("timestamp") or d.get("last_trade_time"))
    spot = _num(d.get("current_price")) or _num(d.get("close")) or _num(d.get("prev_day_close"))
    options = []
    for o in d.get("options", []) or []:
        m = OCC.match(str(o.get("option", "")).replace(" ", ""))
        if not m:
            continue
        root, ymd, right, k = m.groups()
        if root != symbol:
            continue  # skip adjusted or non-standard roots
        iv = _num(o.get("iv"))
        if iv is not None and iv > 3:  # guard against percent units
            iv = iv / 100.0
        options.append({
            "symbol": f"{root}{ymd}{right}{k}",
            "expiry": dt.date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6])).isoformat(),
            "right": right,
            "strike": int(k) / 1000.0,
            "bid": _num(o.get("bid")) or 0.0,
            "ask": _num(o.get("ask")) or 0.0,
            "iv": iv if iv and iv > 0 else None,
            "delta": _num(o.get("delta")),
            "gamma": _num(o.get("gamma")),
            "theta": _num(o.get("theta")),
            "vega": _num(o.get("vega")),
            "open_interest": _num(o.get("open_interest")),
            "volume": _num(o.get("volume")),
            "last": _num(o.get("last_trade_price")),
        })
    return {
        "symbol": symbol,
        "asof": asof.isoformat(sep=" ") if asof else None,
        "spot": spot,
        "prev_close": _num(d.get("prev_day_close")),
        "iv30": _num(d.get("iv30")),
        "options": options,
    }


def parse_history(raw):
    rows = raw.get("data", raw) if isinstance(raw, dict) else raw
    out = []
    for r in rows or []:
        day = str(r.get("date", ""))[:10]
        c = _num(r.get("close"))
        if day and c:
            out.append({"date": day, "close": c})
    out.sort(key=lambda r: r["date"])
    return out


def fetch(symbol, state_dir, stamp):
    """Returns (snapshot, history, raw_paths). History may be [] if that endpoint fails."""
    raw_chain = http_json(CHAIN_URL.format(sym=symbol))
    paths = [save_raw(raw_chain, state_dir, "chain", stamp)]
    try:
        raw_hist = http_json(HIST_URL.format(sym=symbol))
        paths.append(save_raw(raw_hist, state_dir, "history", stamp))
        hist = parse_history(raw_hist)
    except Exception as e:  # history is optional; the rules fall back (see docs/rules/entry.md, R3)
        hist = []
        paths.append(f"history unavailable: {e}")
    return parse_chain(raw_chain, symbol), hist, paths
