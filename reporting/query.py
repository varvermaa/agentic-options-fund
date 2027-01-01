#!/usr/bin/env python3
"""Read-only GraphQL over the fund's records, so a reader gets the fields it names and nothing else (type Query in contracts/schema.graphql).

python3 fund.py query '{ day { actions next } }'
python3 fund.py query '{ vetoes(ticker: "SPY") { reasons } closed(last: 3) { ticker pnl } }'
"""

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import graphql as gql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from storage.lessons import hidden_lesson

DESK = ROOT / "state" / "desk"


def dated_record(kind: str, date: str | None) -> dict[str, Any] | None:
    day = dt.date.fromisoformat(date) if date else dt.datetime.now(ZoneInfo("America/New_York")).date()
    path = DESK / f"{kind}_{day:%Y%m%d}.json"
    return json.loads(path.read_text()) if path.exists() else None


def lines_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def about(ticker: str | None, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if ticker in (None, row.get("ticker"))]


class Records:
    def day(self, _info: gql.GraphQLResolveInfo, date: str | None = None) -> dict[str, Any] | None:
        return dated_record("day", date)

    def candidates(self, _info: gql.GraphQLResolveInfo, date: str | None = None, ticker: str | None = None) -> list[dict[str, Any]]:
        return about(ticker, (dated_record("screen", date) or {"candidates": []})["candidates"])

    def lessons(self, _info: gql.GraphQLResolveInfo, enforced_by_code: bool, seat: str | None = None) -> list[dict[str, Any]]:
        rows = lines_of(ROOT / "records" / "lessons.jsonl")
        return [row for row in rows if not hidden_lesson(row) and bool(row["enforced_by"]) == enforced_by_code and (seat is None or seat in row["seats"])]

    def vetoes(self, _info: gql.GraphQLResolveInfo, date: str | None = None, ticker: str | None = None) -> list[dict[str, Any]]:
        return about(ticker, (dated_record("screen", date) or {"vetoes": []})["vetoes"])

    def closed(self, _info: gql.GraphQLResolveInfo, last: int, ticker: str | None = None) -> list[dict[str, Any]]:
        return about(ticker, lines_of(DESK / "closed.jsonl"))[-last:] if last > 0 else []

    def events(self, _info: gql.GraphQLResolveInfo, ticker: str | None = None) -> list[dict[str, Any]]:
        calendar = json.loads((ROOT / "config/events.json").read_text())
        earnings = [{"ticker": name, "kind": "earnings", **row} for name, row in calendar["earnings"].items() if row.get("date")]
        return about(ticker, calendar["events"] + earnings)


def main(arguments: list[str]) -> None:
    if len(arguments) != 1:
        sys.exit(__doc__)
    result = gql.graphql_sync(gql.build_schema((ROOT / "contracts/schema.graphql").read_text()), arguments[0], Records())
    if result.errors:
        sys.exit("\n".join(error.message for error in result.errors))
    print(json.dumps(result.data, separators=(",", ":"), ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
