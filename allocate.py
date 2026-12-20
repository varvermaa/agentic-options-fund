#!/usr/bin/env python3
"""DUET_FIN reserve sleeve: keep about $25,000 of the paper fund in SGOV (0-3 month T-bill ETF).

Deterministic: buys whole shares up to the target when the holding is more than 2% below it; never sells
except when the target shrinks. Orders go only to Alpaca's paper endpoint. Every action is appended to
state/reserve/ledger.jsonl.
  python3 allocate.py            # place the order if needed (a weekend order queues for Monday's open)
  python3 allocate.py --dry-run
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from antpaper import alpaca  # noqa: E402

TARGET, SYMBOL = 25000.0, "SGOV"


def main(dry):
    d = os.path.join(HERE, "state", "reserve")
    os.makedirs(d, exist_ok=True)
    pos = {p["symbol"]: p for p in alpaca.positions()}
    held = float(pos[SYMBOL]["market_value"]) if SYMBOL in pos else 0.0
    open_orders = [o for o in alpaca.request("GET", alpaca.TRADE + "/v2/orders", {"status": "open", "symbols": SYMBOL})]
    snap = alpaca.stock_snapshot(SYMBOL)
    price = (snap.get("latestTrade") or {}).get("p") or (snap.get("prevDailyBar") or {}).get("c")
    pending = sum(float(o.get("qty") or 0) for o in open_orders if o["side"] == "buy") * price
    gap = TARGET - held - pending
    row = {"time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "held": round(held, 2),
           "pending": round(pending, 2), "price": price, "target": TARGET}
    if gap > TARGET * 0.02:
        qty = int(gap // price)
        row["action"] = f"buy {qty} {SYMBOL}"
        if not dry and qty > 0:
            o = alpaca.request("POST", alpaca.TRADE + "/v2/orders",
                               body={"symbol": SYMBOL, "qty": str(qty), "side": "buy", "type": "market",
                                     "time_in_force": "day", "client_order_id": f"reserve-{dt.date.today()}-{qty}"})
            row["order_id"], row["status"] = o["id"], o["status"]
    else:
        row["action"] = "none (within 2% of target)"
    with open(os.path.join(d, "ledger.jsonl"), "a") as f:
        f.write(json.dumps(row) + "\n")
    print(row)


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
