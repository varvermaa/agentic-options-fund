"""Evaluation 1: a new trade goes out only on fresh and complete market data; a close never waits for it."""
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.test_acceptance import ROOT, TEST_RUN, aws_run, covers, live_page, raised, tables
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
                                                (SHORT_STRIKE, {"delta": None}), (SHORT_STRIKE, {"bp": 1.6, "ap": 1.4}), (LONG_STRIKE, {"bp": 0.6, "ap": 0.4})])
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
@pytest.mark.parametrize(("kind", "missing"), [("unquoted", 0), ("lost", 3)])
def test_the_options_people_hold_are_compared_with_the_full_list(world: World, kind: str, missing: int) -> None:
    world.book[kind] = [occ("SPY", DAYS_TO_EXPIRY, "P", strike) for strike in (70, 71, 72)]
    screened(world)
    world.decide("SPY")
    row, = checks(world)
    assert row["options_missing"] == missing and row["options_listed"] > 3 and row["passed"] and len(world.desk_orders()) == 1
    share = 100 * (1 - missing / row["options_listed"])
    assert f"{share:.1f}%" in world.run("fund.py", "data_checks").text


@covers("AC128")
def test_a_full_list_that_cannot_be_read_is_recorded_as_unknown(world: World) -> None:
    world.book["contracts_down"] = True
    screened(world)
    world.decide("SPY")
    row, = checks(world)
    assert row["options_listed"] is None and row["options_missing"] is None and len(world.desk_orders()) == 1
    assert "unknown" in world.run("fund.py", "data_checks").text


@covers("AC129")
def test_rows_read_back_as_written_raise_nothing(world: World, tmp_path: Path) -> None:
    aws_run(world, tmp_path, TEST_RUN)
    saved = world.run("reporting/fund_tables.py", "preview")
    assert saved.code == 0 and not [a for a in raised(world) if " stored " in a]


@covers("AC129", "AC130", "AC131")
@pytest.mark.parametrize("harm", ["ROW_LOST", "ROW_GARBLED"])
def test_a_lost_or_changed_row_is_named_once_a_day(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harm: str) -> None:
    experiment = json.loads((world.folder / "records/experiments.json").read_text())
    name = (experiment if isinstance(experiment, list) else experiment["experiments"])[0]["id"]
    monkeypatch.setenv(harm, f"fund-experiments {name}")
    aws_run(world, tmp_path, TEST_RUN)
    aws_run(world, tmp_path, TEST_RUN)
    told = [a for key, a in raised(world).items() if " stored " in key]
    assert len(told) == 1 and "fund-experiments" in told[0]["text"] and name in told[0]["text"]
    assert live_page(world)["value"]
    event, = tables(world)["fund-events"].values()
    assert (event["table"], event["kind"]) == ("fund-experiments", "MISSING" if harm == "ROW_LOST" else "DIFFERENT") and name in event["row_key"]
    assert event["differences"] if harm == "ROW_GARBLED" else True
    score = tables(world)["fund-scores"][f"{event['date']}|stored_rows"]
    line, = live_page(world)["evaluations"]
    assert score["of"] - score["passed"] == 1 and not line["met"] and line["share"] < 100
    assert "garbled" not in json.dumps(live_page(world)) and "event_id" not in json.dumps(live_page(world))
    assert name not in json.dumps(live_page(world)["alerts"])


@covers("AC130", "AC131")
def test_a_clean_day_has_a_full_score_and_no_event(world: World, tmp_path: Path) -> None:
    aws_run(world, tmp_path, TEST_RUN)
    aws_run(world, tmp_path, TEST_RUN)
    assert not tables(world).get("fund-events")
    line, = live_page(world)["evaluations"]
    assert line["evaluation"] == "stored_rows" and line["passed"] == line["of"] > 10 and line["share"] == 100 and line["met"]


@covers("AC131")
def test_checks_before_trades_are_scored_by_day_newest_first(world: World, tmp_path: Path) -> None:
    row = {"time": "x", "ticker": "SPY", "short_age": 4.0, "long_age": 9.0, "missing": [], "options_received": 50, "options_incomplete": 0, "options_listed": 100,
           "options_missing": 0, "passed": True}
    rows = [{**row, "date": day(-3)}, {**row, "date": day(-1), "options_missing": 2}, {**row, "date": day(-1), "passed": False, "long_age": 400.0, "options_missing": None}]
    (world.folder / "records/data_checks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    aws_run(world, tmp_path, TEST_RUN)
    lines = live_page(world)["evaluations"]
    assert [line["date"] for line in lines] == sorted((line["date"] for line in lines), reverse=True)
    found = {(line["date"], line["evaluation"]): line for line in lines}
    prices, arrived = found[day(-1), "live_prices"], found[day(-1), "options_arrived"]
    assert (prices["passed"], prices["of"], prices["met"], prices["oldest_quote"]) == (1, 2, False, 9.0)
    assert (arrived["passed"], arrived["of"], arrived["share"], arrived["met"]) == (98, 100, 98.0, False)
    assert found[day(-3), "live_prices"]["met"] and found[day(-3), "options_arrived"]["met"]


@covers("AC132")
def test_every_title_in_the_menu_opens_its_own_screen() -> None:
    page = (ROOT / "reporting/page/index.html").read_text()
    titles, screens = re.findall(r'<a href="#(\w+)">', page), re.findall(r'<(?:div|section) id="\w+" data-page="(\w+)"', page)
    assert len(titles) == len(set(titles)) >= 8 and set(titles) == set(screens)
    assert len(re.findall(r"<section ", page)) + 1 == len(screens)
