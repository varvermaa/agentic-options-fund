"""A GraphQL query returns only the fields it names from the fund's records, and can change nothing."""

import json
from typing import Any

import pytest

from tests.e2e.world import World, day

CLOSED = [{"date": day(-i), "ticker": ticker, "scenario": "s", "pnl": pnl, "rule": "TAKE_PROFIT", "contracts": 1} for i, ticker, pnl in ((2, "SPY", 62.4), (1, "QQQ", -10.0))]


def ask(world: World, query: str) -> Any:
    result = world.run("reporting/query.py", query)
    assert result.code == 0, result.text
    return json.loads(result.text)


def test_the_days_log_answers_with_only_the_named_fields(world: World) -> None:
    world.ping()
    answer = ask(world, "{ day { screened actions } }")
    assert answer["day"]["screened"] is True and set(answer["day"]) == {"screened", "actions"}


def test_one_tickers_veto_is_read_without_the_rest_of_the_screen(world: World) -> None:
    world.ping()
    [veto] = ask(world, '{ vetoes(ticker: "SPY") { ticker reasons metrics { iv30 } } }')["vetoes"]
    assert veto["ticker"] == "SPY" and veto["reasons"] and set(veto["metrics"]) == {"iv30"}


def test_a_candidate_waiting_for_a_decision_is_readable(world: World) -> None:
    world.list_ticker("SPY")
    world.ping()
    assert ask(world, "{ candidates { ticker short_strike } }")["candidates"][0]["ticker"] == "SPY"


def test_closed_trades_are_limited_and_filtered(world: World) -> None:
    folder = world.folder / "state/desk"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "closed.jsonl").write_text("".join(json.dumps(row) + "\n" for row in CLOSED))
    assert ask(world, "{ closed(last: 1) { ticker pnl } }") == {"closed": [{"ticker": "QQQ", "pnl": -10.0}]}
    assert ask(world, '{ closed(ticker: "SPY") { pnl } closed_none: closed(last: 0) { pnl } }') == {"closed": [{"pnl": 62.4}], "closed_none": []}


def test_events_include_earnings(world: World) -> None:
    world.set_events(macro_in_days=20, earnings={"NVDA": world.confirmed_earnings(9)})
    assert ask(world, '{ events(ticker: "NVDA") { date kind } }') == {"events": [{"date": day(9), "kind": "earnings"}]}


def test_lessons_reach_the_seat_that_must_remember_them(world: World) -> None:
    rows = ask(world, '{ lessons(seat: "portfolio-manager") { lesson seats enforced_by } }')["lessons"]
    assert rows and all("portfolio-manager" in row["seats"] and row["enforced_by"] is None for row in rows)


def test_missing_records_are_empty_not_an_error(world: World) -> None:
    assert ask(world, '{ day(date: "2020-01-01") { actions } vetoes(date: "2020-01-01") { ticker } closed { pnl } }') == {"day": None, "vetoes": [], "closed": []}


@pytest.mark.parametrize("query", ["{ day { secret } }", "mutation { day { actions } }", '{ day(date: "../../alpaca_key_id") { actions } }'])
def test_a_bad_query_fails_with_a_message(world: World, query: str) -> None:
    result = world.run("reporting/query.py", query)
    assert result.code != 0 and result.text and "Traceback" not in result.text
