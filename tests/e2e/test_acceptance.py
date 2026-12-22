"""One end-to-end test per criterion in tests/acceptance.json, run through the command line against the fake exchange."""

import json
import math
import re
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.world import DAYS_TO_EXPIRY, ROOT, Result, World, closes, occ

CRITERIA = {c["id"] for c in json.loads((ROOT / "tests/acceptance.json").read_text())}
COVERED: set[str] = set()
MIDDAY = 200
QUIET, WAKE = 0, 10


def covers[F: Callable[..., None]](*criteria: str) -> Callable[[F], F]:
    COVERED.update(criteria)
    return lambda test: test


def candidates(result: Result) -> dict[str, dict[str, Any]]:
    line = next((text for text in result.text.splitlines() if text.startswith("  candidates: ")), "  candidates: []")
    return {c["ticker"]: c for c in json.loads(line.removeprefix("  candidates: "))}


def realized_volatility(prices: list[float]) -> float:
    returns = [math.log(b / a) for a, b in zip(prices[-31:], prices[-30:], strict=False)]
    return statistics.stdev(returns) * math.sqrt(252)


@covers("AC01")
def test_nothing_to_do_is_quiet(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    result = world.ping()
    assert (result.code, result.text[:5], world.desk_orders("")) == (QUIET, "QUIET", [])


@covers("AC02")
def test_no_screen_outside_the_trade_window(world: World) -> None:
    world.list_ticker("SPY")
    world.set_minutes_to_close(MIDDAY)
    result = world.ping()
    assert result.code == QUIET and not candidates(result) and not world.desk_orders("")


@covers("AC03")
@pytest.mark.parametrize(("volatility_gap", "is_candidate"), [(0.029, False), (0.031, True)])
def test_implied_volatility_must_exceed_realized_by_three_points(world: World, volatility_gap: float, is_candidate: bool) -> None:
    world.list_ticker("SPY", iv=realized_volatility(closes(0.1, 0.5)) + volatility_gap, wobble=0.5)
    assert ("SPY" in candidates(world.ping())) == is_candidate


@covers("AC04")
def test_structure_follows_the_trend(world: World) -> None:
    world.list_ticker("SPY")
    world.list_ticker("QQQ", daily_step=0.0)
    found = candidates(world.ping())
    assert set(found) == {"SPY"}
    assert found["SPY"]["strategy"] == "BULL_PUT_SPREAD" and found["SPY"]["short_strike"] < min(closes(0.1, 0.0)[-20:])


@covers("AC05")
def test_short_delta_outside_the_band_is_rejected(world: World) -> None:
    world.list_ticker("SPY")
    assert candidates(world.ping())["SPY"]["short_delta"] == -0.19


@covers("AC05")
def test_no_trade_when_only_a_high_delta_strike_is_liquid(world: World) -> None:
    world.list_ticker("SPY")
    for strike_inside_delta_band in range(85, 91):
        world.quote(occ("SPY", DAYS_TO_EXPIRY, "P", strike_inside_delta_band), 1.0, 9.0)
    assert not candidates(world.ping())


@covers("AC06")
@pytest.mark.parametrize(("price_step", "is_candidate"), [(0.144, False), (0.154, True)], ids=["credit_0.70", "credit_0.75"])
def test_credit_must_reach_fifteen_percent_of_width(world: World, price_step: float, is_candidate: bool) -> None:
    world.list_ticker("SPY", price_step=price_step)
    assert ("SPY" in candidates(world.ping())) == is_candidate


@covers("AC07")
@pytest.mark.parametrize(("contracts_held", "is_candidate"), [(23, True), (24, False)], ids=["heat_9200", "heat_9600"])
def test_total_open_risk_stays_under_ten_percent(world: World, contracts_held: int, is_candidate: bool) -> None:
    world.list_ticker("SPY")
    world.hold_spread("QQQ", close_cost=0.8, contracts=contracts_held)
    assert ("SPY" in candidates(world.ping())) == is_candidate


@covers("AC08")
@pytest.mark.parametrize("same_sector_held", [False, True])
def test_one_position_per_sector_and_ticker(world: World, same_sector_held: bool) -> None:
    earnings = {t: world.confirmed_earnings(DAYS_TO_EXPIRY + 5) for t in ("NVDA", "ANT")}
    world.set_events(macro_in_days=20, earnings=earnings)
    world.list_ticker("NVDA")
    if same_sector_held:
        world.list_ticker("ANT")
        world.hold_spread("ANT", close_cost=0.8)
    assert set(candidates(world.ping())) == (set() if same_sector_held else {"NVDA"})


@covers("AC09", "AC10", "AC11")
@pytest.mark.parametrize(
    ("close_cost", "days_left", "rule"),
    [(0.50, 20, "TAKE_PROFIT"), (2.75, 20, "STOP_LOSS"), (0.80, 7, "DTE_EXIT"), (0.52, 20, None), (2.73, 20, None), (0.80, 8, None)],
)
def test_exits_fire_exactly_at_their_trigger(world: World, close_cost: float, days_left: int, rule: str | None) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.hold_spread("QQQ", close_cost, days_left)
    result = world.ping()
    sides = [[leg["side"] for leg in order["legs"]] for order in world.desk_orders("DESK-X-")]
    if rule is None:
        assert (result.code, sides) == (QUIET, [])
    else:
        assert result.code == WAKE and result.reasons == ["EXIT"] and f"QQQ {rule} filled" in result.text
        assert sides == [["buy", "sell"]] and [p["symbol"] for p in world.book["positions"]] == ["SGOV"]


@covers("AC12")
def test_company_event_before_expiry_is_a_veto(world: World) -> None:
    world.set_events(macro_in_days=20, company=[{"ticker": "SPY", "date": world.confirmed_earnings(10)["date"], "kind": "FDA decision", "source": "test"}])
    world.list_ticker("SPY")
    assert not candidates(world.ping())
    assert "NO TRADE" in world.decide("SPY").text and not world.desk_orders()


@covers("AC12", "AC14")
def test_unknown_earnings_date_is_refused_at_execution(world: World) -> None:
    world.list_ticker("NVDA")
    assert candidates(world.ping())["NVDA"]["look_up"] == ["NVDA earnings date is not confirmed"]
    result = world.decide("NVDA")
    assert "NO TRADE" in result.text and "not confirmed" in result.text and not world.desk_orders()


@covers("AC13")
@pytest.mark.parametrize(("cpi_in_days", "another_spread_open", "is_candidate"), [(35, True, True), (1, False, True), (1, True, False)])
def test_macro_date_only_blocks_a_second_spread(world: World, cpi_in_days: int, another_spread_open: bool, is_candidate: bool) -> None:
    world.set_events(macro_in_days=cpi_in_days)
    world.list_ticker("SPY")
    if another_spread_open:
        world.hold_spread("QQQ", close_cost=0.8)
    assert ("SPY" in candidates(world.ping())) == is_candidate


@covers("AC15")
def test_halt_blocks_entries_but_not_exits(world: World) -> None:
    world.list_ticker("SPY")
    assert "SPY" in candidates(world.ping())
    world.halt()
    world.hold_spread("QQQ", close_cost=0.4)
    assert "HALT" in world.decide("SPY").text and not world.desk_orders()
    assert "EXIT" in world.ping().reasons and len(world.desk_orders("DESK-X-")) == 1


@covers("AC16")
def test_fifteen_percent_drawdown_halts_the_desk(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.book["account"]["equity"] = "84000"
    result = world.ping()
    assert result.code == WAKE and "ALARM" in result.reasons and (world.folder / "state/desk/HALT").exists()


@covers("AC17")
def test_heat_over_the_cap_is_an_alarm(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.hold_spread("QQQ", close_cost=0.8, contracts=27)
    result = world.ping()
    assert result.code == WAKE and result.reasons == ["ALARM"] and "heat" in result.text


@covers("AC18")
def test_uncovered_short_leg_is_an_alarm(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.hold_leg(occ("QQQ", 20, "P", 87), -1, 1.5)
    result = world.ping()
    assert result.code == WAKE and result.reasons == ["ALARM"] and not world.desk_orders("")


@covers("AC19")
@pytest.mark.parametrize(("strikes", "bid", "ask"), [(range(80, 86), 0.04, 0.06), (range(85, 91), 0.0, 0.0)], ids=["long_bid_too_low", "short_has_no_quote"])
def test_illiquid_legs_are_rejected(world: World, strikes: range, bid: float, ask: float) -> None:
    world.list_ticker("SPY")
    for strike in strikes:
        world.quote(occ("SPY", DAYS_TO_EXPIRY, "P", strike), bid, ask)
    assert not candidates(world.ping())


@covers("AC20")
def test_unfilled_exit_is_sent_again_next_hour(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.hold_spread("QQQ", close_cost=0.4)
    world.book["orders_fill"] = False
    assert "unfilled" in world.ping().text
    orders_after_first_try = len(world.desk_orders("DESK-X-"))
    world.book["orders_fill"] = True
    result = world.ping()
    assert result.reasons == ["EXIT"] and "filled" in result.text and len(world.desk_orders("DESK-X-")) > orders_after_first_try


@covers("AC21")
def test_agents_can_only_approve_what_the_code_screened(world: World) -> None:
    world.list_ticker("SPY")
    world.ping()
    for changes in ({"short_strike": 86}, {"short_strike": 88, "long_strike": 83}, {"confidence_score": 300}, {"surprise": 1}):
        assert "NO TRADE" in world.decide("SPY", **changes).text
    assert not world.desk_orders()


@covers("AC22", "AC23")
@pytest.mark.parametrize(
    ("past_results", "contracts"),
    [((), 1), ((50, 40, 60), 4), ((50, 40, -30), 1), ((50, 50, 50, 50, 50, -30), 9)],
    ids=["new_scenario_500", "three_wins_2000", "two_of_three_500", "six_trades_4000"],
)
def test_size_is_earned_in_the_same_scenario(world: World, past_results: tuple[float, ...], contracts: int) -> None:
    world.closed_trades(*past_results)
    world.list_ticker("SPY")
    found = candidates(world.ping())["SPY"]
    assert (found["max_contracts"], found["max_loss_per_contract"]) == (contracts, 403.3)


@covers("AC24")
def test_live_broker_host_is_refused(world: World) -> None:
    attempt = "from antpaper import alpaca\ntry:\n    alpaca.request('POST', 'https://api.alpaca.markets/v2/orders', body={})\nexcept ValueError as e:\n    print(e)"
    assert "refusing to call api.alpaca.markets" in world.run("-c", attempt).text


@covers("AC25")
@pytest.mark.parametrize("tool", ["place_option_order", "place_stock_order", "place_crypto_order", "cancel_order_by_id", "cancel_all_orders", "replace_order_by_id",
                                  "close_position", "close_all_positions", "exercise_options_position", "update_account_config"])
def test_order_tools_are_denied_to_every_agent(tool: str) -> None:
    denied = json.loads((ROOT / ".claude/settings.json").read_text())["permissions"]["deny"]
    assert f"mcp__Alpaca_Paper_Trading__{tool}" in denied
    assert not [p.name for p in Path(ROOT / ".claude/agents").glob("*.md") if re.search(rf"\b\w*{tool}\b", p.read_text())]


def test_a_trade_from_screen_to_profit(world: World) -> None:
    world.list_ticker("SPY")
    assert "SPY" in candidates(world.ping())
    assert '"result": "filled"' in world.decide("SPY").text
    for strike, bid in ((87, 0.45), (82, 0.10)):
        world.quote(occ("SPY", DAYS_TO_EXPIRY, "P", strike), bid, bid + 0.02)
    world.set_minutes_to_close(MIDDAY)
    assert "SPY TAKE_PROFIT filled" in world.ping().text
    closed = [json.loads(line) for line in (world.folder / "state/desk/closed.jsonl").read_text().splitlines()]
    assert [(t["scenario"], t["pnl"]) for t in closed] == [("BULL_PUT_SPREAD|up", 62.4)]


def test_every_criterion_has_a_test() -> None:
    assert COVERED == CRITERIA
