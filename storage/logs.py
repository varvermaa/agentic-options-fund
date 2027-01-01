"""The logs under state/metrics/: how every layer writes and reads them."""
import datetime as dt
import json
import os
from typing import Any
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ET = ZoneInfo("America/New_York")
DIR = os.path.join(HERE, "state", "metrics")
STAGE_OWNERS = {"event-check": "event-analyst", "data": "data-engineer", "risk-check": "risk-manager", "schedule": "code-engineer",
          "monitoring": "portfolio-manager", "price-gap": "risk-manager", "execution": "execution-trader"}


def now_et() -> dt.datetime:
    return dt.datetime.now(ET)


def write(name: str, row: dict[str, Any]) -> None:
    """Never raises: a broken metric must not stop a trade or an exit."""
    try:
        os.makedirs(DIR, exist_ok=True)
        with open(os.path.join(DIR, name), "a") as f:
            f.write(json.dumps({"time": now_et().isoformat(timespec="seconds"), **row}, default=str) + "\n")
    except Exception:
        pass


def read_lines(path: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def rows(name: str) -> list[dict[str, Any]]:
    return read_lines(os.path.join(DIR, name))


def api_kind(method: str, url: str) -> tuple[str, str]:
    """(kind, seat) for an Alpaca URL: the seat is the owner of that data, not a separate login."""
    path = url.split("?")[0]
    if "/orders" in path:
        return ("order-read" if method == "GET" else "order-write"), "execution-trader"
    if "/news" in path:
        return "news", "event-analyst"
    if "data.alpaca.markets" in path:
        return ("option-data" if "/options/" in path else "stock-data"), "quant-researcher"
    if "/contracts" in path:
        return "contracts", "quant-researcher"
    if "/clock" in path or "/calendar" in path:
        return "clock", "code-engineer"
    return "account", "risk-manager"


def log_api(method: str, url: str, seconds: float, ok: bool, attempts: int, error: object = "") -> None:
    kind, seat = api_kind(method, url)
    write(f"api_{now_et():%Y%m}.jsonl", {"kind": kind, "seat": seat, "ms": round(seconds * 1000), "ok": ok, "attempts": attempts, "error": str(error)[:160]})


def log_session(seat: str, job: str, ok: bool, seconds: float, note: object = "") -> None:
    write("sessions.jsonl", {"seat": seat, "job": job, "ok": ok, "sec": round(seconds, 1), "note": str(note)[:200]})


def log_signal(trade: str, code: str) -> None:
    write("signals.jsonl", {"trade": trade, "code": code})


def log_miss(trade: str, stage: str, why: str, source: str = "manual") -> None:
    if stage not in STAGE_OWNERS:
        raise SystemExit(f"unknown stage {stage}; use one of {', '.join(STAGE_OWNERS)}")
    write("misses.jsonl", {"trade": trade, "stage": stage, "seat": STAGE_OWNERS[stage], "why": why, "source": source})


def log_strategy(sid: str, name: str, trade: str) -> None:
    write("strategies.jsonl", {"strategy_id": sid, "name": name, "trade": trade})
