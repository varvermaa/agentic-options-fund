"""Cboe-format chain parsing (Cboe bot-blocks cloud machines) and history; live quotes come from alpaca.py."""
import datetime as dt
import gzip
import json
import os
import re
import ssl
import urllib.request
from typing import Any

CHAIN_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{sym}.json"
HIST_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/charts/historical/{sym}.json"
OCC = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")
LARGEST_IV_QUOTED_AS_FRACTION = 3


def http_json(url: str, timeout: float = 40) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research script)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
        return json.loads(r.read().decode("utf-8"))


def save_raw(obj: object, state_dir: str, kind: str, stamp: str) -> str:
    d = os.path.join(state_dir, "raw")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{stamp}_{kind}.json.gz")
    with gzip.open(path, "wt") as f:
        json.dump(obj, f)
    return path


def load_raw(path: str) -> Any:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as f:
        return json.load(f)


def _num(v: Any) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_ts(ts: object) -> dt.datetime | None:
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


def parse_chain(raw: Any, symbol: str) -> Any:
    d = raw.get("data", raw) if isinstance(raw, dict) else {}
    asof = _parse_ts(raw.get("timestamp") or d.get("timestamp") or d.get("last_trade_time"))
    spot = _num(d.get("current_price")) or _num(d.get("close")) or _num(d.get("prev_day_close"))
    options = []
    for o in d.get("options", []) or []:
        m = OCC.match(str(o.get("option", "")).replace(" ", ""))
        if not m:
            continue
        root, ymd, right, k = m.groups()
        is_adjusted_or_nonstandard_root = root != symbol
        if is_adjusted_or_nonstandard_root:
            continue
        iv = _num(o.get("iv"))
        if iv is not None and iv > LARGEST_IV_QUOTED_AS_FRACTION:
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


def parse_history(raw: Any) -> list[dict[str, Any]]:
    rows = raw.get("data", raw) if isinstance(raw, dict) else raw
    out: list[dict[str, Any]] = []
    for r in rows or []:
        day = str(r.get("date", ""))[:10]
        c = _num(r.get("close"))
        if day and c:
            out.append({"date": day, "close": c})
    out.sort(key=lambda r: r["date"])
    return out


def fetch(symbol: str, state_dir: str, stamp: str) -> tuple[Any, list[dict[str, Any]], list[str]]:
    """Returns (snapshot, history, raw_paths). History is optional: [] if that endpoint fails."""
    raw_chain = http_json(CHAIN_URL.format(sym=symbol))
    paths = [save_raw(raw_chain, state_dir, "chain", stamp)]
    try:
        raw_hist = http_json(HIST_URL.format(sym=symbol))
        paths.append(save_raw(raw_hist, state_dir, "history", stamp))
        hist = parse_history(raw_hist)
    except Exception as e:
        hist = []
        paths.append(f"history unavailable: {e}")
    return parse_chain(raw_chain, symbol), hist, paths
