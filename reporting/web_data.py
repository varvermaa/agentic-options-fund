#!/usr/bin/env python3
"""Builds reporting/page/data.json from table rows only: `python3 fund.py web_data` previews from the account and records, `from-tables` reads DynamoDB."""
import datetime as dt
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import firm
from contracts.contract import WebData
from contracts.validate import contract_problems
from reporting import fund_tables, results
from storage.files import rows
from trading import alpaca, desk, vrp, watch
from trading.trend_rule import POT

DATA_FILE = ROOT / "reporting/page/data.json"
PAYOFF_STEPS = 40
ALERT_DAYS = 7
ORDER_FIELDS = ("order_id", "opened_by")
ORDER_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|(?:(?<=fund-trades )|(?<=fund-exits )|(?<=fund-expenses ))[^\s:]+|(?<![\d.])\d{12}(?![\d.])")
MISSED_CAUSES = {"event-check": "A company or economic event we did not check", "data": "Missing or wrong data", "risk-check": "A risk check that missed it",
                 "schedule": "A late or missed run", "monitoring": "Monitoring saw it too late", "price-gap": "The price jumped past our exit",
                 "execution": "An order that did not fill"}
type Row = dict[str, Any]


def strategy_words() -> str:
    return ("We get paid for insuring a rising fund or company against a large fall, with the most we can lose fixed before we start. "
            "We only open a trade that passes every rule; until then the money waits in cash.")


def no_trade_words() -> str:
    days = rows(ROOT / "records/screen_days.csv")
    last = f" Last check ({days[-1]['date']}): {days[-1]['decided']}" if days else ""
    return f"No option trade is open: nothing has met our rules.{last}"


def paper_rule() -> str | None:
    days = rows(ROOT / "records/trend_days.csv")
    if not days:
        return None
    last = days[-1]
    stopped = " The rule has ended: it reached its loss limit." if last["ended"] == "yes" else ""
    return (f"On paper only, with no real order: we follow a rule that holds a fund moving three times as much as the Nasdaq while the market trends up. "
            f"On {last['date']} it held {float(last['share']):.0%} of its pretend ${POT:,} there; that pot is worth ${float(last['value']):,.0f}, "
            f"against ${float(last['held_value']):,.0f} for simply holding the Nasdaq.{stopped}")


def order_ids(tables: dict[str, list[Row]]) -> list[str]:
    """Every order id the tables hold, longest first."""
    found = {part for name in tables for row in tables[name] for field in ORDER_FIELDS for part in str(row.get(field) or "").split(", ") if part}
    return sorted(found, key=len, reverse=True)


def without_order_ids(value: Any, ids: list[str]) -> Any:
    """The same data with no order id field and no order or account id inside a text; for anything published."""
    if isinstance(value, dict):
        return {k: without_order_ids(v, ids) for k, v in value.items() if k not in ORDER_FIELDS}
    if isinstance(value, list):
        return [without_order_ids(v, ids) for v in value]
    if not isinstance(value, str):
        return value
    for known in ids:
        value = value.replace(known, "an order")
    return ORDER_ID.sub("an order", value)


def recent_alerts(found: list[Row]) -> list[Row]:
    """The newest first; those about rows name private ones, so they stay off the page."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=ALERT_DAYS)
    public = (a for a in found if str(a.get("alert_id")).split()[1:2] not in (["stored"], ["rows"]))
    return sorted((a for a in public if dt.datetime.fromisoformat(a["time"]) >= since), key=lambda a: dt.datetime.fromisoformat(a["time"]), reverse=True)


def money_at(price: float, legs: list[Row], per_share: float, contracts: int, costs: float) -> float:
    """Profit if the spread expires with the underlying at this price."""
    total = per_share
    for leg in legs:
        option: Any = vrp.parse_occ(leg["symbol"])
        intrinsic = max(0.0, price - option["strike"] if option["right"] == "C" else option["strike"] - price)
        total += intrinsic if leg["side"] == "buy" else -intrinsic
    return total * 100 * contracts - costs


def shape(legs: list[Row], per_share: float, contracts: int, costs: float) -> Row:
    """Best, worst, break-even and the payoff line of a two-strike spread."""
    low, high = sorted(vrp.parse_occ(leg["symbol"])["strike"] for leg in legs)  # type: ignore[index]
    at_low, at_high = (money_at(k, legs, per_share, contracts, costs) for k in (low, high))
    even = low + (high - low) * -at_low / (at_high - at_low)
    width = high - low
    grid = [low - width + 3 * width * i / PAYOFF_STEPS for i in range(PAYOFF_STEPS + 1)]
    prices = sorted({round(p, 4) for p in (*grid, low, high, even)})
    return {"max_profit": round(max(at_low, at_high), 2), "max_loss": round(min(at_low, at_high), 2), "break_even": round(even, 4),
            "payoff": [{"price": p, "profit": round(money_at(p, legs, per_share, contracts, costs), 2)} for p in prices]}


def is_vertical(legs: list[Row]) -> bool:
    options: list[Any] = [vrp.parse_occ(leg["symbol"]) for leg in legs]
    return (sorted(str(leg["side"]) for leg in legs) == ["buy", "sell"] and len({(o["right"], o["expiry"]) for o in options}) == 1
            and options[0]["strike"] != options[1]["strike"])


def profit_now(legs: list[Row], per_share: float, contracts: int, costs: float, mids: dict[str, float | None]) -> float | None:
    """What closing at the mids would leave after all fees; None when a leg has no usable mid."""
    sold, bought = (mids.get(next(leg["symbol"] for leg in legs if leg["side"] == side)) for side in ("sell", "buy"))
    return None if sold is None or bought is None else round((per_share - sold + bought) * 100 * contracts - 2 * costs, 2)


def strategy_name(ticker: str, legs: list[Row], per_share: float, test: bool) -> str:
    kind = "put" if vrp.parse_occ(legs[0]["symbol"])["right"] == "P" else "call"  # type: ignore[index]
    return f"{ticker} {'test ' if test else ''}{kind} spread we {'sold' if per_share > 0 else 'bought'}"


def spreads(lots: list[fund_tables.Lot], tests: set[str], mids: dict[str, float | None], today: dt.date) -> tuple[list[Row], list[Row]]:
    """One entry for what each opening order has closed and one for what it still holds; and the finished trades among them."""
    commission = fund_tables.commission()
    lots = [lot for lot in lots if is_vertical(lot.trade["legs"])]
    seen: Counter[str] = Counter()
    out: list[Row] = []
    finished: list[Row] = []
    for lot in lots:
        trade, legs = lot.trade, lot.trade["legs"]
        expiry: dt.date = vrp.parse_occ(legs[0]["symbol"])["expiry"]  # type: ignore[index]
        closed = sum(c.contracts for c in lot.closes)
        for contracts, is_open in ((closed, False), (lot.left, expiry >= today)):
            if not contracts:
                continue
            name = f"{trade['ticker']}-{expiry}"
            seen[name] += 1
            costs = fund_tables.fees(trade, contracts, commission)
            was_closed = contracts == closed and not is_open and bool(lot.closes)
            test = trade["order_id"] in tests
            result = round(sum(fund_tables.profit(lot, c, commission) for c in lot.closes), 2) if was_closed else None
            paid = 2 * costs if was_closed else costs
            if result is not None:
                finished.append({"name": strategy_name(trade["ticker"], legs, trade["net_per_share"], test), "result": result,
                                 "orders": {trade["order_id"], *(c.order_id for c in lot.closes)}})
            out.append({"id": f"{name}-{seen[name]}{'-TEST' if test else ''}", "ticker": trade["ticker"],
                        "status": "open" if is_open else "closed", "legs": fund_tables.strikes_text(legs), "opened": str(fund_tables.eastern_day(trade["filled_at"])),
                        "closed": None if is_open else lot.closes[-1].date if was_closed else str(expiry), "expiry": str(expiry), "contracts": contracts,
                        "entry_per_share": trade["net_per_share"], "fees": round(paid, 2), **shape(legs, trade["net_per_share"], contracts, costs),
                        "profit_now": profit_now(legs, trade["net_per_share"], contracts, costs, mids) if is_open else None,
                        "days_left": (expiry - today).days if is_open else None,
                        "result": result})
    return out, finished


def holdings(value: float, cash: float, t_bills: float, trading: bool) -> list[Row]:
    out = [{"name": "T-bills", "what": "Money already spent on running costs, parked in short US government debt", "value": round(t_bills, 2)},
           {"name": "Cash", "what": "Waiting for a trade that meets our rules", "value": round(cash, 2)}]
    other = round(value - cash - t_bills, 2)
    if trading or other:
        out.append({"name": "Options", "what": "Open trades, valued within what they can pay at expiry", "value": other})
    return out


def score_line(key: str, name: str, value: float | None, unit: str, target: float | None = None, above: bool = False) -> Row:
    """One figure; `above` means reaching the target exactly does not meet it."""
    met = None if value is None or target is None else value > target if above else value >= target
    return {"id": key, "name": name, "value": value, "unit": unit, "target": target, "met": met}


def scorecard(finished: list[Row], days: list[dict[str, Any]], cfg: Row) -> list[Row]:
    count, won = len(finished), sum(t["result"] > 0 for t in finished)
    revenue = round(sum(t["result"] for t in finished), 2)
    orders = len(set().union(*(t["orders"] for t in finished)))
    factor = results.profit_factor([{"pnl": t["result"]} for t in finished])
    even = round(results.break_even_rate(cfg), 4)
    market: Row = results.performance(days) if days else {}
    part = {key: round(market[key], 6) if market else None for key in ("fund", "spy", "excess", "max_drop", "drop_now")}
    return [score_line("closed_trades", "Trades closed", count, "count"),
            score_line("won_trades", "Trades won", won, "count"),
            score_line("success_rate", "Share of trades won", round(won / count, 4) if count else None, "percent", even),
            score_line("break_even_rate", "Share needed to break even", even, "percent"),
            score_line("fund_return", "Fund return since the start", part["fund"], "percent"),
            score_line("market_return", "S&P 500 return since the start", part["spy"], "percent"),
            score_line("lead", "Fund ahead of the S&P 500 by", part["excess"], "percent", 0, above=True),
            score_line("profit_factor", "Dollars won per dollar lost", None if factor is None else round(factor, 2), "ratio",
                       cfg["earned_sizing"]["min_profit_factor"]),
            score_line("biggest_drop", "Biggest drop from a peak", part["max_drop"], "percent", -desk.DRAWDOWN_HALT, above=True),
            score_line("drop_now", "Below the peak now", part["drop_now"], "percent"),
            score_line("revenue", "Total profit or loss on closed trades", revenue, "dollars"),
            score_line("filled_orders", "Filled orders behind them", orders, "count"),
            score_line("revenue_per_order", "Profit or loss per order", round(revenue / orders, 2) if orders else None, "dollars")]


def strategy_results(finished: list[Row]) -> list[Row]:
    out = []
    for name in sorted({t["name"] for t in finished}):
        mine = [t["result"] for t in finished if t["name"] == name]
        out.append({"name": name, "closed": len(mine), "won": sum(r > 0 for r in mine), "revenue": round(sum(mine), 2)})
    return out


def missed_losses(found: list[Row]) -> list[Row]:
    out = []
    for cause in MISSED_CAUSES.values():
        mine = [r["dollars"] for r in found if r["cause"] == cause]
        out.append({"cause": cause, "trades": len(mine), "dollars": round(sum(mine), 2)})
    return out


def limit_lines(cfg: Row, weekly: float) -> list[Row]:
    lines = [("risk_per_trade_frac", "Most one trade may lose, of the fund", cfg["risk_per_trade_frac"], "percent"),
             ("max_heat_frac", "Most all open trades together may lose, of the fund", cfg["max_heat_frac"], "percent"),
             ("max_positions_per_sector", "Most open trades in one industry", cfg["max_positions_per_sector"], "count"),
             ("min_iv_rv_spread", "Least extra premium before we sell insurance", cfg["min_iv_rv_spread"], "percent"),
             ("take_profit_frac", "Take the profit at this share of the most a trade can make", cfg["take_profit_frac"], "percent"),
             ("stop_loss_mult", "Cut the loss at this many times the money received", cfg["stop_loss_mult"], "ratio"),
             ("exit_dte", "Close this many days before expiry", cfg["exit_dte"], "count"),
             ("max_fund_loss", "Most the fund may have at risk of loss", firm.MAX_FUND_LOSS_AT_RISK, "dollars"),
             ("max_daily_loss", "Fall in one day that stops new trades", firm.MAX_DAILY_LOSS_FRAC, "percent"),
             ("drawdown_halt", "Fall from the start that halts all new trades", desk.DRAWDOWN_HALT, "percent"),
             ("weekly_cost", "Pretend running cost, next weekly payment", weekly, "dollars")]
    return [{"id": key, "name": name, "value": value, "unit": unit} for key, name, value, unit in lines]


def ladder(cfg: Row) -> list[Row]:
    sizing = cfg["earned_sizing"]
    return [{"closed_trades": 0, "risk": sizing["probation_risk_frac"]}, *({"closed_trades": t["min_trades"], "risk": t["risk_frac"]} for t in sizing["tiers"])]


def running_costs(today: dt.date, completed: int, bills: list[Row], calls: list[Row]) -> Row:
    """Real money spent to run the fund, apart from the pretend weekly cost; unknown without an AWS reading."""
    since = firm.REAL_COSTS_SINCE
    months = (today.year - since.year) * 12 + today.month - since.month + (today.day >= since.day)
    claude = firm.CLAUDE_MONTHLY_USD * months
    newest: Row = max(bills, key=lambda r: r["read_on"], default={})
    aws = newest.get("total")
    total = None if aws is None else round(claude + aws, 2)
    month = f"{today:%Y-%m}"
    models = sum(row["cost"] for row in calls if row["time"].startswith(month))
    cap = json.loads((ROOT / "config/workers.json").read_text())["monthly_cap_usd"]
    return {"since": str(since), "claude_monthly": firm.CLAUDE_MONTHLY_USD, "claude": claude, "aws": aws, "aws_read_on": newest.get("read_on"), "total": total,
            "models_this_month": round(models, 2), "models_monthly_cap": cap,
            "per_trade": None if total is None or not completed else round(total / completed, 2)}


def evaluations(scores: list[Row]) -> list[Row]:
    """The daily scores, newest day first; a share is rounded down, so that 100 only ever means all."""
    order = list(firm.EVALUATION_TARGETS)
    lines = []
    for row in sorted(sorted(scores, key=lambda r: order.index(r["evaluation"])), key=lambda r: r["date"], reverse=True):
        if row["of"]:
            target = firm.EVALUATION_TARGETS[row["evaluation"]]
            lines.append({**row, "share": row["passed"] * 1000 // row["of"] / 10, "target": target, "met": row["passed"] * 100 >= target * row["of"]})
    return lines


def unrealized_total(shown: list[Row]) -> float | None:
    open_now = [s["profit_now"] for s in shown if s["status"] == "open"]
    return None if None in open_now else round(sum(open_now), 2)


def newest_mids(positions: list[Row]) -> dict[str, float | None]:
    last = max((p["date"] for p in positions), default="")
    return {p["symbol"]: p.get("mid") for p in positions if p["date"] == last}


def web_data(tables: dict[str, list[Row]]) -> Row:
    """Every figure on the page, from table rows, the settings and the words in the repository; no broker call."""
    days = sorted(tables.get("fund-days", []), key=lambda r: r["date"])
    if not days or any(days[-1].get(field) is None for field in ("cash", "t_bills", "updated")):
        raise ValueError("the days table has no current row")
    now = days[-1]
    today = dt.date.fromisoformat(now["date"])
    cfg, value = desk.cfg_load(), now["value"]
    trades = sorted(tables.get("fund-trades", []), key=lambda t: (t["filled_at"], t["order_id"]))
    lots, _, _ = fund_tables.pair(trades, fund_tables.commission())
    shown, finished = spreads(lots, {t["order_id"] for t in trades if t.get("test")}, newest_mids(tables.get("fund-positions", [])), today)
    priced = [d for d in days if d.get("market") is not None]
    if priced and now.get("market") is None:
        priced.append({**now, "market": priced[-1]["market"]})
    market = [{"date": d["date"], "value": d["value"], "low": d["value"] if d.get("low") is None else d["low"], "spy": d["market"]} for d in priced]
    weekly = firm.weekly_cost(today)
    trading = any(s["status"] == "open" for s in shown)
    paper = sorted(tables.get("fund-paper-trades", []), key=lambda r: (r["opened"], r["ticker"], r["setting"], len(r["trade_id"]), r["trade_id"]))
    return {"updated": now["updated"], "value": value, "start_value": results.START_EQUITY, "profit": round(value - results.START_EQUITY, 2),
            "weekly_cost": weekly, "cost_paid": now["t_bills"], "strategy": strategy_words(), "no_trade_reason": None if trading else no_trade_words(),
            "holdings": holdings(value, now["cash"], now["t_bills"], trading),
            "history": [{key: d.get(key) for key in ("date", "value", "low", "market", "decision")} for d in days],
            "spreads": shown, "paper_rule": paper_rule(), "scorecard": scorecard(finished, market, cfg), "strategies": strategy_results(finished),
            "missed": missed_losses(tables.get("fund-missed", [])), "limits": limit_lines(cfg, weekly), "ladder": ladder(cfg), "paper_trades": paper,
            "alerts": without_order_ids(recent_alerts(tables.get("fund-alerts", [])), order_ids(tables)),
            "evaluations": evaluations(tables.get("fund-scores", [])),
            "running_costs": running_costs(today, len(finished), tables.get("fund-bills", []), tables.get("fund-ai-calls", [])),
            "realized": round(sum(t["result"] for t in finished), 2), "unrealized": unrealized_total(shown)}


def checked(tables: dict[str, list[Row]]) -> Row:
    data = web_data(tables)
    wrong = contract_problems(data, WebData)
    if wrong:
        raise ValueError(f"the page data is broken: {'; '.join(wrong[:3])}")
    return data


def main(arguments: list[str]) -> None:
    if arguments not in ([], ["from-tables"]):
        sys.exit(__doc__)
    fund_tables.write_only_to_aws()
    try:
        data = checked(fund_tables.read_tables() if arguments else fund_tables.gather()[0])
        text = json.dumps(data, indent=1, allow_nan=False) + "\n"
    except Exception as problem:
        reason = watch.refusal(problem) if isinstance(problem, alpaca.AlpacaError) else " ".join(f"{type(problem).__name__}: {problem}".split())[:300]
        sys.exit(f"web data: kept the old file: {reason}")
    DATA_FILE.parent.mkdir(exist_ok=True)
    fresh = DATA_FILE.with_suffix(".tmp")
    fresh.write_text(text)
    os.replace(fresh, DATA_FILE)
    print(f"wrote reporting/page/data.json: value ${data['value']:,.0f}, {len(data['spreads'])} spreads")


if __name__ == "__main__":
    main(sys.argv[1:])
