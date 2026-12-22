#!/usr/bin/env python3
"""Client-requested TEST trades on the Alpaca paper account, kept out of the sleeves' books and the learner.

  python3 ops/test_trade.py status          # each test order's status and fills
  python3 ops/test_trade.py cancel-open     # cancel unfilled test orders (PM only, and only if the client says so: H9)
"""
import datetime as dt
import json
import os
import sys
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import alpaca, execute, vrp
from antpaper.contract import Quote

DIR = os.path.join(HERE, "state", "TEST")
LOG = os.path.join(DIR, "orders.jsonl")


def records() -> list[dict[str, Any]]:
    if not os.path.exists(LOG):
        return []
    with open(LOG) as f:
        return [json.loads(x) for x in f if x.strip()]


def place(name: str, legs: list[dict[str, str]], qty: int, credit: float, max_loss: float, note: str) -> dict[str, Any]:
    """Opens legs at a limit; credit > 0 is the net credit per share."""
    os.makedirs(DIR, exist_ok=True)
    cid = f"TEST-{name}-{dt.date.today():%Y%m%d}"
    o = alpaca.submit_mleg([{**l, "intent": "open"} for l in legs], qty, credit, cid)
    rec = {"time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "name": name, "client_order_id": cid,
           "order_id": o["id"], "status": o["status"], "qty": qty, "limit_credit": credit, "max_loss": max_loss,
           "legs": legs, "note": note}
    with open(LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def status() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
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


def holdings() -> dict[str, int]:
    """Signed qty per symbol from filled TEST orders, for the sleeves' reconciliation."""
    have: dict[str, int] = {}
    for r in status():
        q = int(r.get("filled_qty") or 0)
        for l in r["legs"]:
            have[l["symbol"]] = have.get(l["symbol"], 0) + (q if l["side"] == "buy" else -q)
    return {k: v for k, v in have.items() if v}


def open_spreads(positions: list[dict[str, Any]], recs: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Filled two-leg TEST credit spreads whose legs are both still held, in the shape vrp.exit_signal reads."""
    recs = status() if recs is None else recs
    closed = {r["closes"] for r in recs if r.get("closes") and r["live_status"] == "filled"}
    held = {p["symbol"]: float(p["qty"]) for p in positions}
    out = []
    for r in recs:
        if r.get("closes") or r["client_order_id"] in closed or r["live_status"] != "filled" or len(r["legs"]) != 2:
            continue
        short = next((l["symbol"] for l in r["legs"] if l["side"] == "sell"), None)
        long = next((l["symbol"] for l in r["legs"] if l["side"] == "buy"), None)
        if not short or not long or held.get(short, 0) >= 0 or held.get(long, 0) <= 0:
            continue
        o: Any = vrp.parse_occ(short)
        out.append({"client_order_id": r["client_order_id"], "ticker": o["root"], "expiry": str(o["expiry"]), "short_symbol": short,
                    "long_symbol": long, "entry_credit": r["fill_credit"], "contracts": int(r["filled_qty"])})
    return out


def close(cid: str, cfg: dict[str, Any], quotes: dict[str, Quote]) -> dict[str, Any]:
    """Close one TEST spread through the normal price ladder and log it, so holdings() nets to zero."""
    t = next((s for s in open_spreads(alpaca.positions()) if s["client_order_id"] == cid), None)
    if t is None:
        raise SystemExit(f"no open TEST spread {cid}")
    legs = [{"symbol": t["short_symbol"], "side": "buy"}, {"symbol": t["long_symbol"], "side": "sell"}]
    new = f"TEST-X-{t['ticker']}-{dt.datetime.now(dt.UTC):%Y%m%d-%H%M}"
    res = execute.execute(legs, t["contracts"], quotes, cfg, True, new)
    if res["status"] == "filled":
        debit = -res["net"]
        pnl = round((t["entry_credit"] - debit) * 100 * t["contracts"] - 4 * cfg["commission_per_contract"] * t["contracts"], 2)
        if debit - t["entry_credit"] >= cfg["stop_loss_mult"] * t["entry_credit"]:
            from ops import metrics
            metrics.check_stop(cid, t["entry_credit"], debit, cfg)
        with open(LOG, "a") as f:
            f.write(json.dumps({"time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "client_order_id": new, "closes": cid, "pnl": pnl,
                                "order_id": res["order_id"], "status": "filled", "qty": t["contracts"], "max_loss": 0, "legs": legs}) + "\n")
        res = {**res, "pnl": pnl, "client_order_id": new}
    return res


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "cancel-open":
        for r in status():
            if r["live_status"] in ("new", "accepted", "pending_new", "partially_filled"):
                alpaca.cancel_order(r["order_id"])
                print("cancelled", r["client_order_id"])
    elif cmd == "close":
        import run_desk
        c, sp = run_desk.cfg_load(), open_spreads(alpaca.positions())
        print(json.dumps(close(sys.argv[2], c, run_desk.leg_quotes([x[k] for x in sp for k in ("short_symbol", "long_symbol")])), default=str))
    else:
        for r in status():
            print(r["client_order_id"], r["live_status"], "fill credit", r.get("fill_credit"), "max loss", r["max_loss"])
