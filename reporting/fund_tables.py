#!/usr/bin/env python3
"""The fund tables, rebuilt from the paper account and this machine's records; `save` also reads the AWS bill and publishes the page.

python3 fund.py tables preview   prints {table: rows}
python3 fund.py tables save      writes the rows to DynamoDB, publishes the page and prints what went wrong by kind
"""
import contextlib
import datetime as dt
import http.client
import json
import os
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config.firm import COST_FUND, costs_paid
from contracts import contract
from contracts.contract import EventKind, Quote
from contracts.validate import contract_problems
from reporting import results
from storage.files import rows
from trading import alpaca, desk, vrp

ORDERS_SECONDS = 30
BILL_SINCE = "2026-12-31"
BILL_EVERY_DAYS = 7
FROM_RECORDS = ("fund-decisions", "fund-backtests", "fund-experiments", "fund-paper-trades", "fund-missed", "fund-lessons")
KEPT_WHEN_UNKNOWN = ("market", "decision", "cash", "t_bills")
TABLES = json.loads((ROOT / "cloud/tables.json").read_text())
FIGURES_ONLY = ("fund-ai-calls", "fund-scores")
type Row = dict[str, Any]


class Close(NamedTuple):
    order_id: str
    date: str
    contracts: int
    per_share: float


class Lot(NamedTuple):
    trade: Row
    closes: list[Close]

    @property
    def left(self) -> int:
        return int(self.trade["contracts"]) - sum(c.contracts for c in self.closes)


def number(value: Any) -> float | None:
    return None if value is None else float(value)


def eastern_day(stamp: str) -> dt.date:
    return dt.datetime.fromisoformat(stamp).astimezone(alpaca.ET).date()


def option_legs(order: Row) -> list[Row]:
    return [leg for leg in order.get("legs") or [order] if vrp.parse_occ(str(leg.get("symbol") or ""))]


def trade_row(order: Row) -> Row:
    """An order that was cancelled or replaced after a partial fill has no fill time, so the time it ended stands in."""
    legs = option_legs(order)
    ended = None if order.get("status") == "filled" else order.get("canceled_at") or order.get("expired_at") or order.get("updated_at")
    net = number(order.get("filled_avg_price"))
    return {"order_id": order["id"], "filled_at": order.get("filled_at") or ended, "ticker": vrp.OCC.match(legs[0]["symbol"]).group(1),  # type: ignore[union-attr]
            "contracts": int(float(order["filled_qty"])), "net_per_share": None if net is None else -net,
            "opens": all(str(leg.get("position_intent")).endswith("_to_open") for leg in legs), "test": str(order.get("client_order_id")).startswith("TEST-"),
            "legs": [{"symbol": leg["symbol"], "side": leg.get("side"), "intent": leg.get("position_intent"), "price": number(leg.get("filled_avg_price"))} for leg in legs]}


def filled_option_orders(orders: list[Row]) -> list[Row]:
    return [trade_row(o) for o in orders if float(o.get("filled_qty") or 0) and option_legs(o)]


def strikes_text(legs: list[Row]) -> str:
    parts = []
    for leg in sorted(legs, key=lambda x: x["side"] != "sell"):
        option: Any = vrp.parse_occ(leg["symbol"])
        parts.append(f"{'sold' if leg['side'] == 'sell' else 'bought'} {option['strike']:g} {'put' if option['right'] == 'P' else 'call'}")
    return ", ".join(parts)


def fees(trade: Row, contracts: int, commission: float) -> float:
    return round(commission * contracts * len(trade["legs"]), 2)


def profit(lot: Lot, close: Close, commission: float) -> float:
    gross = (lot.trade["net_per_share"] + close.per_share) * 100 * close.contracts
    return float(round(gross - 2 * fees(lot.trade, close.contracts, commission), 2))


def pair(trades: list[Row], commission: float) -> tuple[list[Lot], list[Row], list[str]]:
    """Matches each closing order with the oldest openings on the same legs: (lots, exit rows, problems)."""
    lots: list[Lot] = []
    exits: list[Row] = []
    problems: list[str] = []
    for trade in sorted(trades, key=lambda t: (dt.datetime.fromisoformat(t["filled_at"]), not t["opens"])):
        if trade["opens"]:
            lots.append(Lot(trade, []))
            continue
        symbols = {leg["symbol"] for leg in trade["legs"]}
        wanted, used = trade["contracts"], []
        for lot in lots:
            take = min(wanted, lot.left)
            if take and {leg["symbol"] for leg in lot.trade["legs"]} == symbols:
                close = Close(trade["order_id"], str(eastern_day(trade["filled_at"])), take, trade["net_per_share"])
                lot.closes.append(close)
                used.append((lot, close))
                wanted -= take
        if wanted:
            problems.append(f"fund-exits {trade['order_id']}: no opening found for {wanted} of {trade['contracts']} contracts")
        if used:
            matched = sum(c.contracts for _, c in used)
            exits.append({"order_id": trade["order_id"], "opened_by": ", ".join(lot.trade["order_id"] for lot, _ in used), "date": used[0][1].date,
                          "ticker": trade["ticker"], "legs": strikes_text(used[0][0].trade["legs"]), "contracts": matched,
                          "entry_per_share": round(sum(lot.trade["net_per_share"] * c.contracts for lot, c in used) / matched, 4),
                          "exit_per_share": trade["net_per_share"], "fees": round(sum(2 * fees(lot.trade, c.contracts, commission) for lot, c in used), 2),
                          "profit": round(sum(profit(lot, c, commission) for lot, c in used), 2)})
    return lots, exits, problems


def usable_mid(quantity: float, quote: Quote | None) -> float | None:
    """The mid an open spread may be judged on; a sold option with no bid and a wide ask has none."""
    if quote and quantity < 0 and quote["bid"] == 0 and quote["ask"] > vrp.WORTHLESS_ASK:
        return None
    return vrp.mid(quote)


def positions(today: dt.date, held: list[Row]) -> list[Row]:
    options = [p["symbol"] for p in held if vrp.parse_occ(p["symbol"])]
    quotes = desk.leg_quotes(options) if options else {}
    out = []
    for p in held:
        quantity, entry, value = float(p["qty"]), float(p["avg_entry_price"]), float(p["market_value"])
        gain = p.get("unrealized_pl")
        cost = quantity * entry * (100 if vrp.parse_occ(p["symbol"]) else 1)
        out.append({"date": str(today), "symbol": p["symbol"], "quantity": quantity, "entry_price": entry, "value": value,
                    "profit": round(value - cost if gain is None else float(gain), 2), "mid": usable_mid(quantity, quotes.get(p["symbol"]))})
    return out


def fund_days(now: dt.datetime, held: list[Row]) -> tuple[list[Row], str | None]:
    """The broker's days with the recorded decisions, today last with the money now; and why the history is missing."""
    account, note = alpaca.account(), None
    try:
        history = results.fund_days()
    except Exception as problem:
        history = []
        if getattr(problem, "status", None) != 404:
            note = f"Market history was not read: {' '.join(str(problem).split())[:200]}"
    found: dict[str, Row] = {d["date"]: {"date": d["date"], "value": d["value"], "low": d["low"], "market": d["spy"]} for d in history}
    today, value = str(now.date()), round(vrp.payable_equity(float(account["equity"]), held), 2)
    known = found.get(today, {"date": today, "low": value, "market": None})
    found[today] = {**known, "value": value, "low": min(known["low"], value), "cash": round(float(account["cash"]), 2), "t_bills": round(costs_paid(held), 2),
                    "updated": now.isoformat(timespec="seconds")}
    decided = {r["date"]: r["decided"] for r in rows(ROOT / "records/screen_days.csv")}
    return [{**found[date], "decision": decided.get(date)} for date in sorted(found) if date <= today], note


def expenses(orders: list[Row]) -> list[Row]:
    out = []
    for o in orders:
        if o.get("symbol") != COST_FUND or o.get("side") != "buy" or not float(o.get("filled_qty") or 0):
            continue
        stamp = o.get("filled_at") or o.get("updated_at") or o.get("submitted_at")
        day = eastern_day(stamp) if stamp else None
        amount = float(o.get("notional") or float(o["filled_qty"]) * float(o["filled_avg_price"]))
        week = None if day is None else f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
        out.append({"order_id": o["id"], "date": None if day is None else str(day), "week": week, "amount": round(amount, 2), "fund": COST_FUND})
    return out


def decisions() -> list[Row]:
    found = [(r["date"], "ALL", r["decided"].split(".")[0], r["decided"]) for r in rows(ROOT / "records/screen_days.csv")]
    refused = ROOT / "records/refused.jsonl"
    for line in refused.read_text().splitlines() if refused.exists() else []:
        r = json.loads(line)
        what = f"{r['strategy'].replace('_', ' ').lower()} {r['short_strike']:g}/{r['long_strike']:g} expiring {r['expiry']}"
        found.append((r["date"], r["ticker"], "Refused", f"{what}: {r['reason']}"))
    permanent = ROOT / "records/decisions.jsonl"
    for line in permanent.read_text().splitlines() if permanent.exists() else []:
        try:
            r = json.loads(line)
            found.append((r["date"], r["ticker"], r["decision"], r["reason"]))
        except (ValueError, KeyError, TypeError):
            print(f"unreadable decision record: {line[:80]}", file=sys.stderr)
    merged: dict[tuple[str, str], tuple[list[str], list[str]]] = {}
    for date, ticker, decision, reason in found:
        said, why = merged.setdefault((date, ticker), ([], []))
        said.extend([decision] if decision not in said else [])
        why.extend([reason] if reason not in why else [])
    return [{"date": date, "ticker": ticker, "decision": "; ".join(said), "reason": "; ".join(why)} for (date, ticker), (said, why) in merged.items()]


def record_rows(name: str) -> list[Row]:
    """The rows of records/<name>.jsonl; none when the file is missing or broken."""
    try:
        found = [json.loads(line) for line in (ROOT / f"records/{name}.jsonl").read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []
    return [row for row in found if isinstance(row, dict)]


def lesson_rows() -> list[Row]:
    """One row for each agent a lesson is for; `all` when it is for no single one."""
    return [{"agent": agent, "lesson_id": r.get("id"), "lesson": r.get("lesson"), "evidence": r.get("evidence"),
             "status": "retired" if r.get("retired") else r.get("status") or "trusted", "retest": r.get("retest")}
            for r in record_rows("lessons") for agent in r.get("seats") or ["all"]]


def experiments() -> tuple[list[Row], list[Row]]:
    """(backtest rows, experiment rows); a second result on one day is numbered so that neither replaces the other."""
    backtests, known = [], []
    path = ROOT / "records/experiments.json"
    for e in json.loads(path.read_text()) if path.exists() else []:
        seen: Counter[str] = Counter()
        for result in e["results"]:
            seen[result["run"]] += 1
            run = result["run"] if seen[result["run"]] == 1 else f"{result['run']} #{seen[result['run']]}"
            backtests.append({"experiment_id": e["id"], "run": run, "verdict": result["verdict"], "strategies": e.get("strategies", [])})
        known.append({"experiment_id": e["id"], "registered": e["registered"], "metric": e["metric"], "hypothesis": e["hypothesis"], "change": e["change"],
                      "runs": len(e["results"])})
    return backtests, known


def fitting(table: str, found: list[Row], problems: list[str]) -> list[Row]:
    key, kind = TABLES[table]["key"], getattr(contract, TABLES[table]["schema"]["title"])
    good = []
    for row in found:
        wrong = contract_problems(row, kind)
        if wrong:
            problems.append(f"{table} {' '.join(str(row.get(k)) for k in key)}: {'; '.join(wrong)}")
        else:
            good.append(row)
    return good


def commission() -> float:
    return float(json.loads((ROOT / "config/desk.json").read_text())["commission_per_contract"])


def gather() -> tuple[dict[str, list[Row]], list[str], str | None]:
    """Every table's rows that fit their schema except the bills and alerts, what was left out, and why the market history is missing."""
    now = dt.datetime.now(alpaca.ET)
    orders = alpaca.all_orders(deadline=time.monotonic() + ORDERS_SECONDS)
    held = alpaca.positions()
    problems: list[str] = []
    trades = fitting("fund-trades", filled_option_orders(orders), problems)
    _, exits, unmatched = pair(trades, commission())
    backtests, known = experiments()
    days, note = fund_days(now, held)
    found = {"fund-positions": positions(now.date(), held), "fund-exits": exits, "fund-decisions": decisions(), "fund-backtests": backtests,
             "fund-experiments": known, "fund-expenses": expenses(orders), "fund-days": days, "fund-paper-trades": record_rows("paper_trades"),
             "fund-missed": record_rows("missed"), "fund-lessons": lesson_rows()}
    return {"fund-trades": trades} | {table: fitting(table, part, problems) for table, part in found.items()}, problems + unmatched, note


def write_only_to_aws() -> None:
    """Every HTTP request of this process passes through putrequest, so nothing but a read can reach any host outside AWS."""
    send = http.client.HTTPConnection.putrequest

    def checked(connection: http.client.HTTPConnection, method: str, url: str, *args: Any, **kwargs: Any) -> None:
        host = getattr(connection, "_tunnel_host", None) or connection.host
        if method != "GET" and not host.endswith(".amazonaws.com"):
            raise PermissionError(f"the table writer refuses to send {method} to {host}")
        send(connection, method, url, *args, **kwargs)

    http.client.HTTPConnection.putrequest = checked  # type: ignore[assignment,method-assign]


def plain(value: Any) -> Any:
    """DynamoDB's decimals back as the numbers that were written."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return [plain(v) for v in value] if isinstance(value, list) else value


def database() -> Any:
    import boto3  # type: ignore[import-not-found]
    return boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION"))


def stored(store: Any, name: str, **asked: Any) -> list[Row]:
    table, found = store.Table(name), []
    options: Row = dict(asked)
    while True:
        page = table.scan(**options)
        found += [plain(item) for item in page["Items"]]
        if not page.get("LastEvaluatedKey"):
            return found
        options = {**asked, "ExclusiveStartKey": page["LastEvaluatedKey"]}


def read_tables() -> dict[str, list[Row]]:
    """The rows of every table the page shows; one that holds only a figure counts as empty when it cannot be read."""
    store = database()
    found = {name: stored(store, name) for name in TABLES if name not in (*FIGURES_ONLY, "fund-events")}
    for name in FIGURES_ONLY:
        with contextlib.suppress(Exception):
            found[name] = stored(store, name)
    return found


def merged_day(new: Row, old: Row) -> Row:
    """A saved day never loses what was known about it, and its lowest value never rises."""
    lows = [low for low in (new.get("low"), old.get("low")) if low is not None]
    kept = {field: old[field] for field in KEPT_WHEN_UNKNOWN if new.get(field) is None and old.get(field) is not None}
    return {**new, **kept, **({"low": min(lows)} if lows else {})}


def put(store: Any, name: str, found: list[Row]) -> None:
    table = store.Table(name)
    for row in found:
        table.put_item(Item=json.loads(json.dumps(row), parse_float=Decimal))


class Fault(NamedTuple):
    table: str
    key: str
    kind: EventKind
    differences: Row

    def words(self) -> str:
        return f"{self.table} could not be read back" if self.kind == "UNREADABLE" else f"{self.table} {self.key} is {self.kind.lower()}"


def read_back(store: Any, name: str, written: list[Row]) -> tuple[int, int, list[Fault]]:
    """(rows the same, rows written, faults) from a consistent read of one table just written; it never raises and never writes."""
    rows_by_key: dict[str, Row] = {}
    try:
        keys = TABLES[name]["key"]
        rows_by_key = {" ".join(str(row[k]) for k in keys): plain(json.loads(json.dumps(row), parse_float=Decimal)) for row in written}
        if not rows_by_key:
            return 0, 0, []
        found = {" ".join(str(row.get(k)) for k in keys): row for row in stored(store, name, ConsistentRead=True)}
        faults = []
        for key, row in rows_by_key.items():
            if key not in found:
                faults.append(Fault(name, key, "MISSING", {}))
            elif found[key] != row:
                fields = {k: {"written": row.get(k), "stored": found[key].get(k)} for k in {*row, *found[key]} if row.get(k) != found[key].get(k)}
                faults.append(Fault(name, key, "DIFFERENT", fields))
        return len(rows_by_key) - len(faults), len(rows_by_key), faults
    except Exception:
        return 0, len(rows_by_key), [Fault(name, "all rows", "UNREADABLE", {})]


def check_scores(checks: list[Row]) -> list[Row]:
    """Each day's scores of the checks made just before new trades."""
    out: list[Row] = []
    for date in sorted({str(row["date"]) for row in checks if row.get("date")}):
        found = [row for row in checks if row.get("date") == date]
        passed = [row for row in found if row.get("passed")]
        ages = [row[leg] for row in passed for leg in ("short_age", "long_age") if row.get(leg) is not None]
        prices = {"date": date, "evaluation": "live_prices", "passed": len(passed), "of": len(found)}
        out.append(prices | ({"oldest_quote": max(ages)} if ages else {}))
        counted = [row for row in found if row.get("options_listed") and row.get("options_missing") is not None]
        if counted:
            listed = sum(row["options_listed"] for row in counted)
            out.append({"date": date, "evaluation": "options_arrived", "passed": listed - sum(row["options_missing"] for row in counted), "of": listed})
    return out


def keep_evaluations(store: Any, today: dt.date, faults: list[Fault], scores: list[Row]) -> str | None:
    """Saves one event for each fault and the scores, each over the same day's earlier one: why not, or None."""
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    events = [{"event_id": f"{today} {f.table} {f.key}", "date": str(today), "time": now, "table": f.table, "row_key": f.key, "kind": f.kind,
               "differences": f.differences} for f in faults]
    problem = None
    for name, found in (("fund-events", events), ("fund-scores", scores)):
        try:
            put(store, name, found)
        except Exception as failure:
            problem = f"The evaluations were not saved: {name} {type(failure).__name__}"
    return problem


def moved_lessons(store: Any, found: list[Row]) -> list[Row]:
    """The stored rows an agent no longer has, marked moved; none when no lesson could be read."""
    kept = {(row["agent"], row["lesson_id"]) for row in found}
    return [{**old, "status": "moved"} for old in stored(store, "fund-lessons") if kept and (old["agent"], old["lesson_id"]) not in kept]


def aws_bill(today: dt.date) -> Row:
    """AWS's own total since reading started, before credit."""
    import boto3
    bills = boto3.client("ce", region_name="us-east-1")
    wanted: Row = {"TimePeriod": {"Start": BILL_SINCE, "End": str(today + dt.timedelta(days=1))}, "Granularity": "MONTHLY", "Metrics": ["UnblendedCost"],
                   "Filter": {"Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit"]}}}}
    total = 0.0
    while True:
        reply = bills.get_cost_and_usage(**wanted)
        total += sum(float(period["Total"]["UnblendedCost"]["Amount"]) for period in reply["ResultsByTime"])
        if not reply.get("NextPageToken"):
            return {"read_on": str(today), "since": BILL_SINCE, "total": round(total, 2)}
        wanted["NextPageToken"] = reply["NextPageToken"]


class Saved(NamedTuple):
    bill: str | None
    same: int
    written: int
    differences: list[str]
    evaluations: str | None


def save(tables: dict[str, list[Row]], checks: list[Row]) -> Saved:
    """Writes the rows, then the bill when a new reading is due, reads each written table back and saves the day's scores."""
    store = database()
    saved = {row["date"]: row for row in stored(store, "fund-days")}
    back: list[tuple[int, int, list[Fault]]] = []

    def write(name: str, found: list[Row]) -> None:
        put(store, name, found)
        back.append(read_back(store, name, found))

    for name, found in tables.items():
        if name == "fund-lessons":
            found = [*found, *moved_lessons(store, found)]
        write(name, [merged_day(row, saved.get(row["date"], {})) for row in found] if name == "fund-days" else found)
    today = dt.datetime.now(alpaca.ET).date()
    newest = max((row["read_on"] for row in stored(store, "fund-bills")), default=None)
    bill = None
    if not newest or (today - dt.date.fromisoformat(newest)).days >= BILL_EVERY_DAYS:
        try:
            write("fund-bills", [aws_bill(today)])
        except Exception as problem:
            bill = f"Could not read the AWS bill: {type(problem).__name__}"
    same, written = sum(same for same, _, _ in back), sum(n for _, n, _ in back)
    faults = [fault for _, _, found in back for fault in found]
    scores = [{"date": str(today), "evaluation": "stored_rows", "passed": same, "of": written}, *check_scores(checks)]
    return Saved(bill, same, written, [fault.words() for fault in faults], keep_evaluations(store, today, faults, scores))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["preview"]:
            print(json.dumps(gather()[0]))
        case ["save", *only]:
            write_only_to_aws()
            try:
                tables, left_out, history = gather()
                if "without-records" in only:
                    tables = {name: found for name, found in tables.items() if name not in FROM_RECORDS}
                done = save(tables, [] if "without-records" in only else record_rows("data_checks"))
            except Exception as problem:
                sys.exit(" ".join(f"{type(problem).__name__}: {problem}".split())[:300])
            from reporting import publish_page
            differences = f"Rows read back from the tables differ: {'; '.join(done.differences)}"[:300] if done.differences else None
            print(json.dumps({"problems": left_out, "history": history, "bill": done.bill, "stored": {"same": done.same, "of": done.written},
                              "differences": differences, "evaluations": done.evaluations, "page": None if "without-page" in only else publish_page.publish()}))
        case _:
            sys.exit(__doc__)
