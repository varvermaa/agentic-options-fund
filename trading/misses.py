"""Pings that did not happen and stops that closed late, tagged as misses."""
import datetime as dt
from typing import Any

from storage.logs import ET, log_miss, now_et, rows
from trading import alpaca

PING_HOURS, PING_MIN, GRACE_MIN = range(10, 16), 35, 20
OVERSHOOT = 1.10


def stop_miss(credit: float, debit: float, stop_mult: float, signals: list[str], missed_slot: bool) -> str | None:
    """Stage that let a stop close too far past its trigger, or None; signals are the codes logged by EARLIER pings."""
    if debit - credit <= OVERSHOOT * stop_mult * credit:
        return None
    earlier_ping_saw_the_stop_but_close_did_not_fill = any(s == "STOP_LOSS" for s in signals)
    if earlier_ping_saw_the_stop_but_close_did_not_fill:
        return "execution"
    if signals and signals[-1] == "NO_QUOTE":
        return "data"
    return "schedule" if missed_slot else "price-gap"


def check_stop(trade: str, credit: float, debit: float, cfg: dict[str, Any]) -> None:
    """Called after a STOP_LOSS close; tags an automatic miss."""
    try:
        now = now_et()
        codes_before_this_ping = [s["code"] for s in rows("signals.jsonl") if s["trade"] == trade][:-1]
        stage = stop_miss(credit, debit, cfg["stop_loss_mult"], codes_before_this_ping, bool(missed_pings(now.date(), now)))
        if stage:
            log_miss(trade, stage, f"stop at loss {cfg['stop_loss_mult'] * credit:.2f}/sh, closed at {debit - credit:.2f}/sh", "auto")
    except Exception:
        pass


def missed_slots(pings: list[dt.datetime], day: dt.date, close: dt.datetime, now: dt.datetime, started: dt.datetime) -> list[str]:
    """Hourly slots with no successful ping from 5 minutes before to GRACE_MIN after."""
    out = []
    for h in PING_HOURS:
        slot = dt.datetime(day.year, day.month, day.day, h, PING_MIN, tzinfo=ET)
        end = slot + dt.timedelta(minutes=GRACE_MIN)
        if slot >= close or slot < started or end > now:
            continue
        if not any(slot - dt.timedelta(minutes=5) <= p <= end for p in pings):
            out.append(f"{h}:{PING_MIN}")
    return out


def missed_pings(day: dt.date, now: dt.datetime | None = None) -> list[str]:
    now, ses = now or now_et(), rows("sessions.jsonl")
    if not ses:
        return []
    cal = [c for c in alpaca.request("GET", alpaca.TRADE + "/v2/calendar", {"start": day, "end": day}) or [] if c["date"] == str(day)]
    if not cal:
        return []
    close = dt.datetime.fromisoformat(f"{day}T{cal[0]['close']}").replace(tzinfo=ET)
    pings = [dt.datetime.fromisoformat(s["time"]) - dt.timedelta(seconds=s["sec"]) for s in ses if s["job"] == "ping" and s["ok"]]
    return missed_slots(pings, day, close, now, dt.datetime.fromisoformat(ses[0]["time"]))
