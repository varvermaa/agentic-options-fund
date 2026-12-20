#!/usr/bin/env python3
"""Client-requested TEST trades on the Alpaca paper account, kept out of the sleeves' books and the learner.

Every order's client_order_id starts with "TEST-". Records go to state/TEST/orders.jsonl only; the sleeves'
reconciliation subtracts filled TEST legs (holdings()) so it reports no false difference.
  python3 ops/test_trade.py status          # each test order's status and fills
  python3 ops/test_trade.py cancel-open     # cancel unfilled test orders (risk manager: cancel by Monday's close)
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import alpaca  # noqa: E402

DIR = os.path.join(HERE, "state", "TEST")
LOG = os.path.join(DIR, "orders.jsonl")


def records():
    if not os.path.exists(LOG):
        return []
    with open(LOG) as f:
        return [json.loads(x) for x in f if x.strip()]


def place(name, legs, qty, credit, max_loss, note):
    """legs: [{symbol, side}] opening legs. credit > 0 = net credit per share (limit)."""
    os.makedirs(DIR, exist_ok=True)
    cid = f"TEST-{name}-{dt.date.today():%Y%m%d}"
    o = alpaca.submit_mleg([{**l, "intent": "open"} for l in legs], qty, credit, cid)
    rec = {"time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "name": name, "client_order_id": cid,
           "order_id": o["id"], "status": o["status"], "qty": qty, "limit_credit": credit, "max_loss": max_loss,
           "legs": legs, "note": note}
    with open(LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def status():
    out = []
    for r in records():
        try:
            o = alpaca.get_order(r["order_id"])
        except alpaca.AlpacaError as e:
            out.append({**r, "live_status": f"error {e.status}"})
            continue
        out.append({**r, "live_status": o["status"], "filled_qty": float(o.get("filled_qty") or 0),
                    "fill_credit": -float(o["filled_avg_price"]) if o.get("filled_avg_price") else None,
                    "leg_fills": alpaca.leg_fills(o)})
    return out


def holdings():
    """{symbol: signed qty} held because of filled TEST orders (for the sleeves' reconciliation)."""
    have = {}
    for r in status():
        q = int(r.get("filled_qty") or 0)
        for l in r["legs"]:
            have[l["symbol"]] = have.get(l["symbol"], 0) + (q if l["side"] == "buy" else -q)
    return {k: v for k, v in have.items() if v}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "cancel-open":
        for r in status():
            if r["live_status"] in ("new", "accepted", "pending_new", "partially_filled"):
                alpaca.cancel_order(r["order_id"])
                print("cancelled", r["client_order_id"])
    else:
        for r in status():
            print(r["client_order_id"], r["live_status"], "fill credit", r.get("fill_credit"), "max loss", r["max_loss"])
