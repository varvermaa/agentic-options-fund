#!/usr/bin/env python3
"""`python3 fund.py proposal <decision.json>`: the risk helper's job for a screened trade, written from the fund's own facts."""
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config.firm import spendable
from contracts.contract import Candidate, Spread
from storage import logs
from trading import alpaca, desk, events, freshness, vrp


def quoted(side: str, symbol: str, legs: dict[str, freshness.Leg]) -> str:
    leg = legs.get(symbol, freshness.UNQUOTED)
    age = "no time" if leg.age is None else f"{leg.age:.0f} s old"
    delta = "unknown" if leg.delta is None else f"{leg.delta:.2f}"
    return f"{side} quote now: bid {leg.bid:g}, ask {leg.ask:g}, delta {delta}, {age}"


def known_events(c: Candidate, today: dt.date) -> list[str]:
    calendar = events.load()
    coming = [f"{e['ticker']} {e['kind']} {e['date']}" for e in calendar["events"]
              if e["ticker"] in (c["ticker"], "MACRO") and today.isoformat() <= e["date"] <= c["expiration"]]
    found = calendar["earnings"].get(c["ticker"])
    if c["ticker"] in calendar["no_earnings"]:
        earnings = "none: it reports no earnings"
    elif found:
        earnings = f"{found['date']} ({'confirmed' if found['confirmed'] else 'estimated'}, checked {found['checked']})"
    else:
        earnings = "unknown"
    return [f"earnings: {earnings}", f"events known from today to expiry: {'; '.join(coming) or 'none'}"]


def holding(s: Spread) -> str:
    return f"{s['ticker']} ({s['sector']}) {s['short_strike']:g}/{s['long_strike']:g} x{s['contracts']} expiring {s['expiry']}, max loss ${s['max_loss']:,.0f}"


def text(c: Candidate, cfg: dict[str, Any], now: dt.datetime) -> str:
    today = now.date()
    account, positions = alpaca.account(), alpaca.positions()
    equity = vrp.payable_equity(float(account["equity"]), positions)
    spreads, _ = desk.managed_book(positions, cfg)
    approval = {"ticker": c["ticker"], "strategy": c["strategy"], "expiration": c["expiration"], "short_strike": c["short_strike"], "long_strike": c["long_strike"],
                "decision": "APPROVE", "confidence_score": 0, "binary_catalyst_detected": False, "sector": c["sector"], "veto_reasons": [], "concise_rationale": "-"}
    ok, why, n = vrp.gate(approval, [c], desk.open_risk_rows(spreads, cfg), equity, cfg, desk.closed_trades(), spendable(equity, positions))
    legs = freshness.fetch([c["short_symbol"], c["long_symbol"]])
    read = [r["time"] for r in logs.rows("news.jsonl") if r["ticker"] == c["ticker"] and r["time"].startswith(today.isoformat())]
    others = [f"{r['ticker']} ({r['sector']}, {r.get('source')}) max loss ${r['max_loss']:,.0f}" for r in desk.open_risk_rows(spreads, cfg) if r.get("source") != "desk"]
    return "\n".join([
        f"proposed new trade, written {now.isoformat(timespec='seconds')}",
        f"ticker {c['ticker']} ({c['sector']}), strategy {c['strategy']}, sell strike {c['short_strike']:g}, buy strike {c['long_strike']:g}, "
        f"expiry {c['expiration']}",
        f"credit {c['credit_limit']:g} at the screen, width {c['width']:g}, max loss per contract ${c['max_loss_per_contract']:,.0f}",
        f"contracts {n}, total max loss ${n * c['max_loss_per_contract']:,.0f}, fund value ${equity:,.0f}",
        f"limit checks at the screen's prices: {'passed' if ok else 'failed'}: {'; '.join(why)}",
        quoted("sold", c["short_symbol"], legs), quoted("bought", c["long_symbol"], legs),
        f"news read today: {read[-1] if read else 'not read'}",
        *known_events(c, today),
        f"held: {'; '.join([*map(holding, spreads), *others]) or 'nothing'}"])


def main(arguments: list[str]) -> None:
    if len(arguments) != 1:
        sys.exit(__doc__)
    now = dt.datetime.now(desk.ET)
    screen = desk.jload(str(Path(desk.STATE) / f"screen_{now:%Y%m%d}.json"), {"candidates": []})
    decision = desk.jload(arguments[0], None)
    c = desk.screened_candidate(screen["candidates"], decision)
    if c is None:
        sys.exit("proposal: no candidate of this ticker and strategy was screened today")
    print(json.dumps({"jobs": [{"task": "challenge_trade", "input": text(c, desk.cfg_load(), now)}]}))


if __name__ == "__main__":
    main(sys.argv[1:])
