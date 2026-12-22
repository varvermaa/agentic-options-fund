#!/usr/bin/env python3
"""Pays each week's operating cost by buying SGOV, which is money spent and never sold; --dry-run places nothing."""
import contextlib
import datetime as dt
import json
import os
import sys
import time
from typing import Any, NoReturn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from antpaper import alpaca
from antpaper.firm import COST_FUND, WEEKLY_OPERATING_COST, costs_paid, spendable

LEDGER_FILE = os.path.join(HERE, "state", "reserve", "ledger.jsonl")
HALT_FILES = tuple(os.path.join(HERE, "state", book, "HALT") for book in ("desk", "", "SPY"))
DEAD_STATUSES = ("canceled", "expired", "rejected", "replaced")
FILL_CHECKS, SECONDS_BETWEEN_FILL_CHECKS = 30, 1.0


def died_unpaid(order: dict[str, Any]) -> bool:
    return order["status"] in DEAD_STATUSES and not float(order.get("filled_qty") or 0)


def orders_for_week(today: dt.date, week_id: str) -> list[dict[str, Any]]:
    day_before_monday = today - dt.timedelta(days=today.weekday() + 1)
    listed = alpaca.request("GET", alpaca.TRADE + "/v2/orders",
                            {"status": "all", "symbols": COST_FUND, "after": day_before_monday.isoformat(), "limit": 500})
    return [o for o in listed if str(o.get("client_order_id") or "").startswith(week_id)]


def send_cost_order(client_order_id: str) -> dict[str, Any]:
    body = {"symbol": COST_FUND, "notional": str(WEEKLY_OPERATING_COST), "side": "buy", "type": "market",
            "time_in_force": "day", "client_order_id": client_order_id}
    return dict(alpaca.request("POST", alpaca.TRADE + "/v2/orders", body=body))


def wait_for_fill(order: dict[str, Any]) -> dict[str, Any]:
    """The order's latest known state; a failed status check does not undo a sent order."""
    for _ in range(FILL_CHECKS):
        with contextlib.suppress(alpaca.AlpacaError):
            order = dict(alpaca.get_order(order["id"]))
        if order["status"] == "filled" or order["status"] in DEAD_STATUSES:
            break
        time.sleep(SECONDS_BETWEEN_FILL_CHECKS)
    return order


def record(action: str, account: dict[str, Any], positions: list[dict[str, Any]]) -> str:
    """Appends the ledger row and returns it as one short line."""
    paid, left = costs_paid(positions), spendable(float(account["equity"]), positions)
    row = {"time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "action": action, "costs_paid": round(paid, 2), "spendable": round(left, 2)}
    os.makedirs(os.path.dirname(LEDGER_FILE), exist_ok=True)
    with open(LEDGER_FILE, "a") as f:
        f.write(json.dumps(row) + "\n")
    return f"{action}; spendable ${left:,.0f}; T-bill costs ${paid:,.0f}"


def fail(message: str, account: dict[str, Any], positions: list[dict[str, Any]]) -> NoReturn:
    record(message, account, positions)
    sys.exit(message)


def halt_every_book(reason: str) -> None:
    for path in HALT_FILES:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(reason + "\n")


def main(dry: bool) -> None:
    today = dt.datetime.now(alpaca.ET).date()
    week_id = f"opcost-{today:%G-W%V}"
    earlier = orders_for_week(today, week_id)
    account, positions = alpaca.account(), alpaca.positions()
    if not all(died_unpaid(o) for o in earlier):
        print(record("already paid this week", account, positions))
        return
    left, cash = spendable(float(account["equity"]), positions), float(account["cash"])
    if left < WEEKLY_OPERATING_COST:
        bankrupt = f"bankrupt: spendable ${left:,.0f} cannot cover the ${WEEKLY_OPERATING_COST:,} weekly operating cost"
        if not dry:
            halt_every_book(bankrupt)
        fail(bankrupt, account, positions)
    if cash < WEEKLY_OPERATING_COST:
        fail(f"unpaid: cash ${cash:,.0f} is below the ${WEEKLY_OPERATING_COST:,} weekly operating cost; no buying on margin", account, positions)
    if dry:
        print(record(f"dry run: would pay ${WEEKLY_OPERATING_COST:,} for {week_id}", account, positions))
        return
    client_order_id = f"{week_id}-{len(earlier) + 1}" if earlier else week_id
    try:
        sent = send_cost_order(client_order_id)
    except alpaca.AlpacaError as e:
        fail(f"unpaid: the broker refused the cost order: {' '.join(str(e).split())}", account, positions)
    order = wait_for_fill(sent)
    if died_unpaid(order):
        fail(f"unpaid: cost order {order['status']} with nothing filled", account, positions)
    progress = "filled" if order["status"] == "filled" else "sent, not filled yet"
    print(record(f"paid ${WEEKLY_OPERATING_COST:,} for {week_id} ({progress})", alpaca.account(), alpaca.positions()))


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
