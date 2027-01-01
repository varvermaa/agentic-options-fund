"""Evaluation 1: a new trade goes out only on fresh and complete market data; a close never waits for it."""
import json
from typing import Any

import pytest

from tests.e2e.test_acceptance import covers
from tests.e2e.world import DAYS_TO_EXPIRY, LONG_STRIKE, SHORT_STRIKE, World, day, occ


def screened(world: World) -> World:
    world.list_ticker("SPY")
    world.ping()
    return world


def checks(world: World) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (world.folder / "records/data_checks.jsonl").read_text().splitlines()]


@covers("AC124")
@pytest.mark.parametrize("strike", [SHORT_STRIKE, LONG_STRIKE])
def test_an_old_quote_stops_a_new_trade(world: World, strike: float) -> None:
    screened(world).change_option(strike, age=90)
    refused = world.decide("SPY").text
    assert "NO TRADE" in refused and "60" in refused and not world.desk_orders()
    world.change_option(strike, age=40)
    world.decide("SPY")
    assert len(world.desk_orders()) == 1


@covers("AC124")
@pytest.mark.parametrize(("strike", "change"), [(SHORT_STRIKE, {"age": None}), (LONG_STRIKE, {"age": None}), (SHORT_STRIKE, {"bp": 0}), (LONG_STRIKE, {"ap": 0}),
                                                (SHORT_STRIKE, {"delta": None})])
def test_missing_data_stops_a_new_trade(world: World, strike: float, change: dict[str, Any]) -> None:
    screened(world).change_option(strike, **change)
    assert "NO TRADE" in world.decide("SPY").text and not world.desk_orders()


@covers("AC124")
def test_the_order_uses_the_fresh_prices(world: World) -> None:
    screened(world).change_option(SHORT_STRIKE, bp=2.28, ap=2.32)
    world.decide("SPY")
    order, = world.desk_orders()
    assert abs(float(order["limit_price"])) > 1.2


@covers("AC125")
@pytest.mark.parametrize("change", [{"bp": 0.88, "ap": 0.92}, {"delta": -0.6}])
def test_a_trade_that_no_longer_passes_the_screen_is_refused(world: World, change: dict[str, Any]) -> None:
    screened(world).change_option(SHORT_STRIKE, **change)
    assert "NO TRADE" in world.decide("SPY").text and not world.desk_orders()


@covers("AC126")
def test_a_close_goes_out_on_old_quotes(world: World) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    for option in world.book["tickers"]["SPY"]["options"].values():
        option["latestQuote"]["age"] = 9000
    world.ping()
    assert world.book["orders"]


@covers("AC127")
def test_every_check_is_kept_and_counted(world: World) -> None:
    screened(world).change_option(LONG_STRIKE, age=90)
    world.decide("SPY")
    world.change_option(LONG_STRIKE, age=5)
    world.decide("SPY")
    first, second = checks(world)
    assert (first["date"], first["ticker"], first["passed"], second["passed"]) == (day(0), "SPY", False, True)
    assert 90 <= first["long_age"] < 120 and first["short_age"] < 30 and first["options_received"] >= first["options_incomplete"] >= 0
    report = world.run("fund.py", "data_checks").text
    assert "1 of 2" in report


@covers("AC127")
def test_a_failed_save_stops_nothing(world: World) -> None:
    (world.folder / "records/data_checks.jsonl").mkdir()
    screened(world)
    world.decide("SPY")
    assert len(world.desk_orders()) == 1


@covers("AC127")
def test_code_writes_what_the_risk_helper_reads(world: World) -> None:
    screened(world)
    world.run("reporting/market.py", "news", "SPY")
    path = world.folder / "proposal.json"
    path.write_text(json.dumps({"ticker": "SPY", "strategy": "BULL_PUT_SPREAD"}))
    job, = json.loads(world.run("fund.py", "proposal", str(path)).text)["jobs"]
    assert job["task"] == "challenge_trade"
    assert all(words in job["input"] for words in ("SPY", str(SHORT_STRIKE), str(LONG_STRIKE), day(DAYS_TO_EXPIRY), "credit", "quote", "news", "held"))
    path.write_text(json.dumps({"ticker": "ZZZ", "strategy": "BULL_PUT_SPREAD"}))
    refused = world.run("fund.py", "proposal", str(path))
    assert refused.code != 0 and "jobs" not in refused.text


@covers("AC128")
def test_the_options_received_are_compared_with_the_full_list(world: World) -> None:
    world.book["unquoted"] = [occ("SPY", DAYS_TO_EXPIRY, "P", strike) for strike in (70, 71, 72)]
    screened(world)
    world.decide("SPY")
    row, = checks(world)
    assert row["options_listed"] == row["options_received"] + 3 and row["passed"] and len(world.desk_orders()) == 1
    share = 100 * row["options_received"] / row["options_listed"]
    assert f"{share:.1f}%" in world.run("fund.py", "data_checks").text


@covers("AC128")
def test_a_full_list_that_cannot_be_read_is_recorded_as_unknown(world: World) -> None:
    world.book["contracts_down"] = True
    screened(world)
    world.decide("SPY")
    row, = checks(world)
    assert row["options_listed"] is None and len(world.desk_orders()) == 1
    assert "unknown" in world.run("fund.py", "data_checks").text
