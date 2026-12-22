#!/usr/bin/env python3
"""Keeps about $25,000 of the paper fund in SGOV, the 0-3 month T-bill ETF, by buying whole shares up to target.
  python3 allocate.py            (a weekend order queues for Monday's open)
  python3 allocate.py --dry-run
"""
import datetime as dt
import json
import os
import sys
from typing import cast

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from antpaper import alpaca

TARGET, SYMBOL = 25000.0, "SGOV"
REBALANCE_BAND_FRAC = 0.02
RESERVE_DIR = os.path.join("state", "reserve")
LEDGER_FILE = "ledger.jsonl"


def main(dry: bool) -> None:
    d = os.path.join(HERE, RESERVE_DIR)
    os.makedirs(d, exist_ok=True)
    pos = {p["symbol"]: p for p in alpaca.positions()}
    held = float(pos[SYMBOL]["market_value"]) if SYMBOL in pos else 0.0
    open_orders = list(alpaca.request("GET", alpaca.TRADE + "/v2/orders", {"status": "open", "symbols": SYMBOL}))
    snap = alpaca.stock_snapshot(SYMBOL)
    price = cast(float, (snap.get("latestTrade") or {}).get("p") or (snap.get("prevDailyBar") or {}).get("c"))
    pending = sum(float(o.get("qty") or 0) for o in open_orders if o["side"] == "buy") * price
    gap = TARGET - held - pending
    row = {"time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "held": round(held, 2),
           "pending": round(pending, 2), "price": price, "target": TARGET}
    if gap > TARGET * REBALANCE_BAND_FRAC:
        qty = int(gap // price)
        row["action"] = f"buy {qty} {SYMBOL}"
        if not dry and qty > 0:
            o = alpaca.request("POST", alpaca.TRADE + "/v2/orders",
                               body={"symbol": SYMBOL, "qty": str(qty), "side": "buy", "type": "market",
                                     "time_in_force": "day", "client_order_id": f"reserve-{dt.date.today()}-{qty}"})
            row["order_id"], row["status"] = o["id"], o["status"]
    else:
        row["action"] = f"none (within {REBALANCE_BAND_FRAC:.0%} of target)"
    with open(os.path.join(d, LEDGER_FILE), "a") as f:
        f.write(json.dumps(row) + "\n")
    print(row)


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
