"""One end-to-end test per criterion in tests/acceptance.json, run through the command line against the fake exchange."""

import csv
import datetime as dt
import io
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.e2e.world import DAYS_TO_EXPIRY, NO_PREMIUM, ROOT, TODAY, Result, World, closes, day, occ

CRITERIA = {c["id"] for c in json.loads((ROOT / "tests/acceptance.json").read_text())}
MIDDAY = 200
QUIET, WAKE = 0, 10
FIRST_COST_WEEK = dt.date(2027, 1, 4)


def cost_due(date: dt.date) -> int:
    """The client's schedule: $2,000 in the first week, $2,000 more each week after."""
    return 2000 * max(1, (date - FIRST_COST_WEEK).days // 7 + 1)


def covers[F: Callable[..., None]](*criteria: str) -> Callable[[F], F]:
    """Names the criteria a test proves."""
    assert set(criteria) <= CRITERIA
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
@pytest.mark.parametrize(("contracts_held", "is_candidate"), [(36, True), (37, False)], ids=["heat_14400", "heat_14800"])
def test_total_open_risk_stays_under_fifteen_percent(world: World, contracts_held: int, is_candidate: bool) -> None:
    world.list_ticker("SPY")
    world.hold_spread("QQQ", close_cost=0.8, contracts=contracts_held)
    assert ("SPY" in candidates(world.ping())) == is_candidate


@covers("AC08")
@pytest.mark.parametrize(("held", "is_candidate"), [((), True), (("AVGO",), True), (("AVGO", "AMD"), False), (("NVDA",), False)], ids=["none", "one", "two", "same_ticker"])
def test_two_positions_per_sector_and_one_per_ticker(world: World, held: tuple[str, ...], is_candidate: bool) -> None:
    world.set_events(macro_in_days=20, earnings={t: world.confirmed_earnings(DAYS_TO_EXPIRY + 5) for t in ("NVDA", "AVGO", "AMD")})
    world.list_ticker("NVDA")
    for ticker in held:
        world.list_ticker(ticker)
        world.hold_spread(ticker, close_cost=0.8)
    assert ("NVDA" in candidates(world.ping())) == is_candidate


@covers("AC09", "AC10", "AC11", "AC49")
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
    world.hold_spread("QQQ", close_cost=0.8, contracts=40)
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
    refused: tuple[dict[str, Any], ...] = ({"short_strike": 86}, {"short_strike": 88, "long_strike": 83}, {"confidence_score": 300}, {"surprise": 1})
    for changes in refused:
        assert "NO TRADE" in world.decide("SPY", **changes).text
    assert not world.desk_orders()


@covers("AC22", "AC23")
@pytest.mark.parametrize(
    ("past_results", "contracts"),
    [((), 4), ((50, 40, 60), 4), ((50, 40, -30), 4), ((50, 50, 50, 50, 50, -30), 9)],
    ids=["new_scenario_2000", "three_wins_2000", "two_of_three_2000", "six_trades_4000"],
)
def test_size_is_earned_in_the_same_scenario(world: World, past_results: tuple[float, ...], contracts: int) -> None:
    world.closed_trades(*past_results)
    world.list_ticker("SPY")
    found = candidates(world.ping())["SPY"]
    assert (found["max_contracts"], found["max_loss_per_contract"]) == (contracts, 403.3)


@covers("AC24")
def test_live_broker_host_is_refused(world: World) -> None:
    attempt = "from trading import alpaca\ntry:\n    alpaca.request('POST', 'https://api.alpaca.markets/v2/orders', body={})\nexcept ValueError as e:\n    print(e)"
    assert "refusing to call api.alpaca.markets" in world.run("-c", attempt).text


@covers("AC25")
@pytest.mark.parametrize("tool", ["place_option_order", "place_stock_order", "place_crypto_order", "cancel_order_by_id", "cancel_all_orders", "replace_order_by_id",
                                  "close_position", "close_all_positions", "exercise_options_position", "update_account_config"])
def test_order_tools_are_denied_to_every_agent(tool: str) -> None:
    denied = json.loads((ROOT / ".claude/settings.json").read_text())["permissions"]["deny"]
    assert f"mcp__Alpaca_Paper_Trading__{tool}" in denied
    assert not [p.name for p in Path(ROOT / ".claude/agents").glob("*.md") if re.search(rf"\b\w*{tool}\b", p.read_text())]


def week_id(date: dt.date) -> str:
    return f"opcost-{date:%G-W%V}"


def past_payment(date: dt.date, status: str, filled: str) -> dict[str, Any]:
    return {"id": status, "symbol": "SGOV", "side": "buy", "notional": "2000", "status": status, "filled_qty": filled, "legs": [], "client_order_id": week_id(date)}


@covers("AC26")
def test_the_weekly_cost_is_paid_before_anything_is_opened(world: World) -> None:
    world.list_ticker("SPY")
    assert "SPY" in candidates(world.ping())
    world.decide("SPY")
    first, *later = world.book["orders"]
    assert (first["symbol"], first["side"], float(first["notional"]), first["client_order_id"]) == ("SGOV", "buy", cost_due(TODAY), week_id(TODAY))
    assert later and world.desk_orders() and len(world.cost_payments()) == 1


@covers("AC27")
def test_the_cost_is_paid_once_a_week(world: World) -> None:
    world.book["orders"].append(past_payment(TODAY - dt.timedelta(days=7), "filled", "100"))
    assert [world.run("trading/costs.py").code for _ in range(3)] == [0, 0, 0]
    assert len(world.cost_payments()) == 2 and float(world.book["account"]["cash"]) == 75000 - cost_due(TODAY)


@covers("AC27")
def test_a_payment_that_died_unfilled_is_sent_again(world: World) -> None:
    world.book["orders"].append(past_payment(TODAY, "canceled", "0"))
    world.run("trading/costs.py")
    ids = [o["client_order_id"] for o in world.cost_payments()]
    assert len(set(ids)) == 2 and ids[1].startswith(week_id(TODAY))


@covers("AC26")
def test_a_rehearsal_pays_nothing(world: World) -> None:
    world.run("trading/costs.py", "--dry-run")
    assert not world.cost_payments()


@covers("AC28")
@pytest.mark.parametrize(("t_bills", "contracts", "over_cap"), [(25000, 37, False), (25000, 39, True), (95000, 12, False), (95000, 13, True)])
def test_risk_cap_stays_in_dollars_but_never_exceeds_spendable(world: World, t_bills: float, contracts: int, over_cap: bool) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.set_money(t_bills, 100000 - t_bills)
    world.hold_spread("QQQ", close_cost=0.8, contracts=contracts)
    assert ("ALARM" in world.ping().reasons) == over_cap


@covers("AC28")
@pytest.mark.parametrize(("equity", "cap"), [(100000, 15000), (120000, 15000), (80000, 12000)])
def test_total_risk_never_passes_the_15000_maximum_loss(world: World, equity: int, cap: int) -> None:
    printed = world.run("-c", f"import json\nfrom trading import vrp\nprint(vrp.heat_cap({equity}, 1e9, json.load(open('config/desk.json')))[0])").text
    assert float(printed) == cap


@covers("AC28")
def test_a_new_trade_must_fit_in_spendable_capital(world: World) -> None:
    world.closed_trades(50, 50, 50, 50, 50, -30)
    world.set_money(98000 - cost_due(TODAY), 2000 + cost_due(TODAY))
    world.list_ticker("SPY")
    assert candidates(world.ping())["SPY"]["max_contracts"] == 4


@covers("AC29")
@pytest.mark.parametrize(("t_bills", "cash", "allowed"), [(25000, 75000, 40000), (25000, 3000, 3000), (98000, 40000, 2000), (99999, -50, 0)])
def test_a_sleeve_never_spends_more_than_spendable_or_real_cash(world: World, t_bills: float, cash: float, allowed: float) -> None:
    world.set_money(t_bills, cash)
    printed = world.run("-c", "from trading import weekly\nprint(weekly.live_cash(40000.0))").text
    assert float(printed) == max(allowed, 0)


@covers("AC30")
@pytest.mark.parametrize(
    "call",
    ["'POST', T + '/v2/orders', body={'symbol': 'SGOV', 'qty': '1', 'side': 'sell'}", "'POST', T + '/v2/orders', body={'symbol': 'sgov', 'qty': '1', 'side': 'SELL'}",
     "'POST', T + '/v2/orders', body={'legs': [{'symbol': 'SGOV', 'side': 'sell'}]}", "'DELETE', T + '/v2/positions/SGOV'", "'DELETE', T + '/v2/positions/sgov?qty=1'",
     "'DELETE', T + '/v2/positions/3f1c2e6a-0000-4000-8000-000000000000'", "'DELETE', T + '/v2/positions'", "'DELETE', T + '/v2/positions/'"],
)
def test_t_bills_cannot_be_taken_out(world: World, call: str) -> None:
    attempt = f"from trading import alpaca\nT = alpaca.TRADE\ntry:\n    alpaca.request({call})\n    print('SENT')\nexcept ValueError as e:\n    print(e)"
    result = world.run("-c", attempt)
    assert "refusing" in result.text and "SENT" not in result.text and not world.book["orders"]


@covers("AC31")
def test_a_fund_that_cannot_pay_is_bankrupt_but_still_exits(world: World) -> None:
    world.list_ticker("SPY")
    world.set_money(100500 - cost_due(TODAY), cost_due(TODAY) - 500)
    halts = [world.folder / place / "HALT" for place in ("state/desk", "state", "state/SPY")]
    for halt in halts[1:]:
        halt.unlink()
    result = world.ping()
    assert "ALARM" in result.reasons and "bankrupt" in result.text.lower()
    assert not candidates(result) and not world.book["orders"] and all(halt.exists() for halt in halts)
    world.hold_spread("QQQ", close_cost=0.4)
    assert "EXIT" in world.ping().reasons and len(world.desk_orders("DESK-X-")) == 1


@covers("AC32")
def test_the_cost_is_never_paid_on_margin(world: World) -> None:
    world.list_ticker("SPY")
    world.set_money(25000, cost_due(TODAY) - 500)
    result = world.ping()
    assert "ALARM" in result.reasons and "unpaid" in result.text.lower() and not candidates(result)
    assert "NO TRADE" in world.decide("SPY").text and not world.book["orders"]
    assert not (world.folder / "state/desk/HALT").exists()


@covers("AC33")
def test_the_debrief_shows_what_is_left(world: World) -> None:
    text = next(line for line in world.ping().text.splitlines() if line.startswith("  debrief: "))
    assert len(text.split(" | ")) == 3
    paid = cost_due(TODAY)
    left, weeks, following = 75000 - paid, 0, TODAY + dt.timedelta(days=7)
    while left >= cost_due(following):
        left, weeks, following = left - cost_due(following), weeks + 1, following + dt.timedelta(days=7)
    assert all(figure in text for figure in (f"${75000 - paid:,}", f"${25000 + paid:,}", f"{weeks} more weekly"))


@covers("AC62")
@pytest.mark.parametrize(("date", "amount"), [("2027-01-04", 2000), ("2027-01-10", 2000), ("2027-01-11", 4000), ("2027-03-08", 20000), ("2026-12-31", 2000)])
def test_the_weekly_cost_rises_by_2000_a_week(world: World, date: str, amount: int) -> None:
    printed = world.run("-c", f"import datetime as dt\nfrom config.firm import weekly_cost\nprint(weekly_cost(dt.date.fromisoformat('{date}')))").text
    assert int(printed) == amount


@covers("AC63")
@pytest.mark.parametrize(("spendable", "payments"), [(55500, 6), (42000, 6), (41999, 5), (56000, 7), (1999, 0), (-5, 0)])
def test_affordable_payments_add_up_the_rising_schedule(world: World, spendable: int, payments: int) -> None:
    printed = world.run("-c", f"import datetime as dt\nfrom config.firm import payments_affordable\nprint(payments_affordable({spendable}, dt.date(2027, 1, 4)))").text
    assert int(printed) == payments


@covers("AC34")
@pytest.mark.parametrize("development_copy", [True, False])
@pytest.mark.parametrize("call", ["'POST', T + '/v2/orders', body={'symbol': 'SPY', 'qty': '1', 'side': 'buy'}", "'PATCH', T + '/v2/orders/order-0', body={'limit_price': '1'}",
                                  "'DELETE', T + '/v2/orders/order-0'"])
def test_only_the_live_checkout_can_change_orders(world: World, call: str, development_copy: bool) -> None:
    git = world.folder / ".git"
    if development_copy:
        git.write_text("gitdir: /somewhere/.git/worktrees/copy")
    else:
        git.mkdir()
    world.book["orders"] = [{"id": "order-0", "status": "new", "qty": "1", "legs": [], "client_order_id": "x"}]
    read_first = "from trading import alpaca\nT = alpaca.TRADE\nalpaca.request('GET', T + '/v2/account')\n"
    attempt = f"{read_first}try:\n    alpaca.request({call})\n    print('SENT')\nexcept ValueError as e:\n    print(e)"
    before = [dict(o) for o in world.book["orders"]]
    result = world.run("-c", attempt)
    assert ("refusing" in result.text and "development copy" in result.text and world.book["orders"] == before) if development_copy else "SENT" in result.text


def ready_ant_sleeve(world: World) -> tuple[str, ...]:
    """An ANT sleeve that wants to sell a put spread, run as of a weekday just before the close."""
    session = TODAY - dt.timedelta(days=max(0, TODAY.weekday() - 4))
    now = dt.datetime.combine(session, dt.time(15, 40), ZoneInfo("America/New_York"))
    world.list_ticker("ANT", iv=0.9, daily_step=0.8, wobble=1.0, price_step=0.35)
    world.book["tickers"]["ANT"]["trade"]["t"] = now.isoformat()
    world.book["clock"] = {"is_open": True, "next_close": now.replace(hour=16, minute=0).isoformat(), "next_open": "unused"}
    (world.folder / "state/HALT").unlink()
    return "trading/weekly.py", "--sleeve", "ANT", "--now", f"{now:%Y-%m-%d %H:%M}"


def sleeve_entries(world: World) -> list[dict[str, Any]]:
    return world.desk_orders("ant-")


@covers("AC35", "AC50")
def test_a_sleeve_opens_when_the_books_match(world: World) -> None:
    assert world.run(*ready_ant_sleeve(world)).code == 0
    assert len(sleeve_entries(world)) == 1


@covers("AC35")
def test_a_sleeve_opens_nothing_over_an_unrecorded_position(world: World) -> None:
    command = ready_ant_sleeve(world)
    world.hold_spread("ANT", close_cost=0.8)
    result = world.run(*command)
    assert result.code != 0 and "do not match the broker" in result.text
    assert not sleeve_entries(world)


@covers("AC35")
def test_recorded_trades_still_exit_while_the_books_differ(world: World) -> None:
    command = ready_ant_sleeve(world)
    world.run(*command)
    ledger = world.folder / "state/state.json"
    state = json.loads(ledger.read_text())
    state["last_trade_date"] = None
    ledger.write_text(json.dumps(state))
    for leg in state["positions"][0]["legs"]:
        world.quote(leg["symbol"], 0.10, 0.12) if leg["side"] == "sell" else world.quote(leg["symbol"], 0.08, 0.10)
    world.hold_spread("ANT", close_cost=0.8)
    assert world.run(*command).code != 0
    orders = sleeve_entries(world)
    assert len(orders) == 2 and "-close-" in orders[1]["client_order_id"]


@covers("AC36")
def test_a_desk_position_does_not_block_a_sleeve(world: World) -> None:
    command = ready_ant_sleeve(world)
    world.hold_spread("ANT", close_cost=0.8)
    legs = [{"symbol": occ("ANT", 20, "P", 87), "side": "sell", "filled_qty": "1"}, {"symbol": occ("ANT", 20, "P", 82), "side": "buy", "filled_qty": "1"}]
    world.book["orders"].append({"id": "order-0", "client_order_id": "DESK-ANT-20261201-87-1", "status": "filled", "qty": "1", "filled_qty": "1", "legs": legs})
    assert world.run(*command).code == 0
    assert len(sleeve_entries(world)) == 1


@covers("AC37")
@pytest.mark.parametrize(("legs", "recorded", "allowed"), [
    ([("C", 138, 16), ("C", 139, 18), ("C", 141, -16), ("C", 142, -18)], True, True),
    ([("C", 138, 1), ("C", 141, -1)], True, True),
    ([("C", 138, 1), ("C", 141, -1)], False, False),
    ([("P", 90, -1), ("P", 92, -1), ("P", 85, 1), ("P", 86, 1)], False, False),
    ([("C", 138, 1), ("C", 141, -2)], True, False),
    ([("P", 87, -1), ("C", 82, 1)], False, False),
])
def test_only_recorded_and_covered_positions_may_be_unpaired(world: World, legs: list[tuple[str, float, int]], recorded: bool, allowed: bool) -> None:
    ledger = []
    for right, strike, quantity in legs:
        symbol = occ("ANT", 20, right, strike)
        world.hold_leg(symbol, quantity, 1.0)
        ledger.append({"contracts": abs(quantity), "max_loss": 100, "legs": [{"symbol": symbol, "side": "buy" if quantity > 0 else "sell"}]})
    if recorded:
        (world.folder / "state/state.json").write_text(json.dumps({"positions": ledger}))
    ask = ("import datetime as dt\nfrom trading import alpaca, checks, desk\n"
           "print(checks.run(alpaca.positions(), [], 100000.0, desk.cfg_load(), dt.date.today())[1][0])")
    assert world.run("-c", ask).text.strip().splitlines()[-1] == str(allowed)


@covers("AC38", "AC39", "AC40", "AC41", "AC42", "AC43", "AC44")
@pytest.mark.parametrize(("recorded", "held", "days", "passes"), [(2, 2, 4, True), (0, 2, 4, False), (2, 3, 4, False), (0, 2, 8, True), (0, 0, 4, True)])
def test_seven_day_rule_skips_only_what_a_sleeve_records(world: World, recorded: int, held: int, days: int, passes: bool) -> None:
    buy, sell = occ("ANT", days, "C", 138), occ("ANT", days, "C", 141)
    if held:
        world.hold_leg(buy, held, 2.0)
        world.hold_leg(sell, -held, 1.0)
    if recorded:
        legs = [{"symbol": buy, "side": "buy"}, {"symbol": sell, "side": "sell"}]
        (world.folder / "state/state.json").write_text(json.dumps({"positions": [{"contracts": recorded, "max_loss": 100, "legs": legs}]}))
    ask = ("import datetime as dt\nfrom trading import alpaca, checks, desk\n"
           "got = checks.run(alpaca.positions(), [], 100000.0, desk.cfg_load(), dt.date.fromisoformat('" + day(0) + "'))\n"
           "print(all(ok for ok, text in got if '7 days' in text))")
    assert world.run("-c", ask).text.strip().splitlines()[-1] == str(passes)


@covers("AC45", "AC46")
@pytest.mark.parametrize(("bought", "sold", "counted"), [(900, -500, 99900), (100, -200, 100100), (400, -250, 100000)])
def test_spreads_count_only_within_what_they_can_pay(world: World, bought: int, sold: int, counted: int) -> None:
    world.set_minutes_to_close(MIDDAY)
    for strike, quantity, value in ((138, 1, bought), (141, -1, sold)):
        world.hold_leg(occ("ANT", 20, "C", strike), quantity, 1.0)
        world.book["positions"][-1]["market_value"] = str(value)
    world.ping()
    rows = (world.folder / "state/metrics/equity.jsonl").read_text().splitlines()
    assert json.loads(rows[-1])["equity"] == counted


@covers("AC45")
def test_a_bought_call_has_no_ceiling(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    world.hold_leg(occ("ANT", 20, "C", 138), 1, 1.0)
    world.book["positions"][-1]["market_value"] = "5000"
    world.ping()
    rows = (world.folder / "state/metrics/equity.jsonl").read_text().splitlines()
    assert json.loads(rows[-1])["equity"] == 100000


@covers("AC47", "AC48")
@pytest.mark.parametrize(("read", "entries"), [("never", 0), ("yesterday", 0), ("today", 1)])
def test_no_entry_without_todays_news(world: World, read: str, entries: int) -> None:
    world.list_ticker("SPY")
    world.ping()
    if read == "yesterday":
        log = world.folder / "state/metrics/news.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps({"time": f"{day(-1)}T12:00:00-05:00", "ticker": "SPY"}) + "\n")
    result = world.decide("SPY", read_news=read == "today")
    assert len(world.desk_orders()) == entries
    assert ("news" in result.text) == (entries == 0)


def shadow_trade(**extra: Any) -> dict[str, Any]:
    legs = [{"strike": 130.0, "side": "sell", "right": "P"}, {"strike": 128.0, "side": "buy", "right": "P"}]
    return {"opened": "2026-12-21", "structure": "put_credit_spread", "expiry": "2026-12-31", "legs": legs, "contracts": 8, "entry_per_share": 0.47, **extra}


def test_a_trade_from_screen_to_profit(world: World) -> None:
    world.list_ticker("SPY")
    assert "SPY" in candidates(world.ping())
    assert '"result": "filled"' in world.decide("SPY").text
    for strike, bid in ((87, 0.45), (82, 0.10)):
        world.quote(occ("SPY", DAYS_TO_EXPIRY, "P", strike), bid, bid + 0.02)
    world.set_minutes_to_close(MIDDAY)
    assert "SPY TAKE_PROFIT filled" in world.ping().text
    closed = [json.loads(line) for line in (world.folder / "state/desk/closed.jsonl").read_text().splitlines()]
    assert [(t["scenario"], t["pnl"]) for t in closed] == [("BULL_PUT_SPREAD|up", 249.6)]


@covers("AC65")
@pytest.mark.parametrize(("equity", "is_blocked"), [("97000", True), ("97100", False)])
def test_daily_loss_limit_stops_new_trades_until_the_next_close(world: World, equity: str, is_blocked: bool) -> None:
    world.list_ticker("SPY")
    world.book["account"]["equity"] = equity
    result = world.ping()
    assert ("SPY" in candidates(result)) != is_blocked
    assert ("daily loss limit" in result.text) == ("ALARM" in result.reasons) == is_blocked
    assert not (world.folder / "state/desk/HALT").exists()


@covers("AC65")
def test_daily_loss_limit_refuses_an_approved_trade_but_not_an_exit(world: World) -> None:
    world.list_ticker("SPY")
    assert "SPY" in candidates(world.ping())
    world.book["account"]["equity"] = "97000"
    assert "daily loss limit" in world.decide("SPY").text and not world.desk_orders()
    world.hold_spread("QQQ", close_cost=0.4)
    assert "EXIT" in world.ping().reasons and len(world.desk_orders("DESK-X-")) == 1


@covers("AC65")
@pytest.mark.parametrize("last_close", [None, "0"])
def test_a_missing_last_close_is_not_a_daily_loss(world: World, last_close: str | None) -> None:
    world.list_ticker("SPY")
    world.book["account"]["last_equity"] = last_close
    assert "SPY" in candidates(world.ping())


def learnings_vault(world: World, trades: list[str]) -> Path:
    records = world.folder / "records"
    (records / "strategies.json").write_text(json.dumps({
        "dip-buyer": {"name": "Dip buyer", "bet": "Buying direction", "how": "buys dips", "status": "failed",
                      "verdict": "failed: lost after costs", "source": "test"},
        "untested": {"name": "Untested idea", "bet": "Selling volatility", "how": "waits", "status": "testing", "verdict": "no result yet", "source": "test"}}))
    (records / "market_days.csv").write_text("date,sp500,average_200,vix,vix3m\n2024-01-02,110,100,15.9,20\n2024-01-03,110,100,16,20\n"
                                              "2024-01-04,90,100,29.9,20\n2024-01-05,110,100,30,20\n")
    (records / "stocks.csv").write_text("ticker,kind\nSPY,Index fund\nGLD,Commodity fund\nTLT,Bond fund\n")
    lesson = {"id": "L90", "date": "2024-02-01", "seats": [], "lesson": "Dips keep dipping.", "evidence": "test", "strategies": ["dip-buyer"], "enforced_by": None}
    (records / "lessons.jsonl").write_text(json.dumps(lesson) + "\n")
    (records / "backtests.csv").write_text("strategy,day,ticker,result,harsh,gap,dte,delta,iv_rank,theta,vega\n" + "".join(f"dip-buyer,{t},38,0.2,75,4,-9\n" for t in trades))
    result = world.run("memory/brain.py")
    assert result.code == 0
    return world.folder / "brain"


@covers("AC66")
@pytest.mark.parametrize(
    ("trade", "market"),
    [
        ("2024-01-02,SPY,0.1,0.05,0.03", "Calm rise, rich options"),
        ("2024-01-03,SPY,0.1,0.05,0.029", "Nervous rise, fair options"),
        ("2024-01-04,SPY,0.1,0.05,-0.03", "Fall, cheap options"),
        ("2024-01-05,SPY,0.1,0.05,", "Panic, option price unknown"),
    ],
)
def test_each_trade_lands_in_the_market_type_its_numbers_set(world: World, trade: str, market: str) -> None:
    vault = learnings_vault(world, [trade] * 10)
    learning = (vault / "Learnings" / f"Dip buyer - {market}.md").read_text()
    assert "[[Dip buyer]]" in learning and f"[[{market}]]" in learning and "[[SPY]]" in learning
    assert [p.stem for p in (vault / "Markets").glob("*.md")] == [market]


@covers("AC66")
def test_the_graph_links_strategy_to_market_to_stock_with_the_true_numbers(world: World) -> None:
    calm = [f"2024-01-02,SPY,{r},{h},0.05" for r, h in [(0.2, 0.1)] * 6 + [(-0.1, -0.2)] * 4] + ["2024-01-02,GLD,0.5,0.4,0.05"] * 2
    vault = learnings_vault(world, [*calm, *["2024-01-05,TLT,9,9,0.05"] * 9])
    market = "Calm rise, rich options"
    learning = (vault / "Learnings" / f"Dip buyer - {market}.md").read_text()
    assert "too early" in learning and "[[Index fund]]" in learning and "[[Commodity fund]]" in learning
    assert "12 trades" in learning and "67% won" in learning and "+15.0%" in learning and "+5.0%" in learning
    strategy = (vault / "Strategies" / "Dip buyer.md").read_text()
    assert f"[[Dip buyer - {market}]]" in strategy and "failed: lost after costs" in strategy
    assert "Panic, rich options: 9 trades, too few to judge" in strategy
    assert not (vault / "Learnings" / "Dip buyer - Panic, rich options.md").exists()
    assert "no result yet" in (vault / "Strategies" / "Untested idea.md").read_text()
    assert f"[[Dip buyer - {market}]]" in (vault / "Stocks" / "GLD.md").read_text()
    assert "[[Dip buyer]]" in (vault / "Bets" / "Buying direction.md").read_text() and "[[GLD]]" in (vault / "Kinds" / "Commodity fund.md").read_text()
    assert "[[Dip buyer]]" in (vault / "Lessons" / "L90.md").read_text() and "Panic" in (vault / "Home.md").read_text()
    expiry = (vault / "Levels" / "Expiry 36-60 days.md").read_text()
    assert "[[Dip buyer]]" in expiry and "21 trades" in expiry and "[[Expiry 36-60 days]]" in strategy
    curves = {"Normal volatility curve", "Inverted volatility curve"}
    assert {p.stem for p in (vault / "Levels").glob("*.md")} == {"Expiry 36-60 days", "Delta 0.15-0.30", "High volatility rank", *curves}
    canvas = json.loads((vault / "Learnings.canvas").read_text())
    ids = {n["id"] for n in canvas["nodes"]}
    assert len(ids) == len(canvas["nodes"]) and all({e["fromNode"], e["toNode"]} <= ids for e in canvas["edges"])
    page = (vault / "graph.html").read_text()
    assert "Dip buyer" in page and "http" not in page.replace("http://www.w3.org/2000/svg", "")


@covers("AC66")
def test_every_link_opens_a_note_and_a_rebuild_changes_nothing(world: World) -> None:
    vault = learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 10)
    (vault / "Stocks" / "OLD.md").write_text("left over")
    before = {p.name: p.read_text() for p in vault.rglob("*") if p.is_file() and p.stem != "OLD"}
    assert {link.split("|")[0] for text in before.values() for link in re.findall(r"\[\[([^\]]+)\]\]", text)} <= {name.removesuffix(".md") for name in before}
    world.run("memory/brain.py")
    assert {p.name: p.read_text() for p in vault.rglob("*") if p.is_file()} == before


@covers("AC66")
@pytest.mark.parametrize(
    ("result", "harsh", "verdict"),
    [("0.1", "0.05", "promising"), ("0.1", "-0.01", "unclear"), ("-0.1", "-0.2", "loses")],
)
def test_the_verdict_of_a_learning_follows_the_formula(world: World, result: str, harsh: str, verdict: str) -> None:
    months = "".join(f"2024-{m:02d}-15,110,100,12,20\n" for m in range(1, 13))
    trades = [f"2024-{m:02d}-15,SPY,{float(result) * (1 + 0.1 * (m % 3))},{harsh},0.05" for m in range(1, 13) for _ in range(3)]
    learnings_vault(world, [])
    (world.folder / "records/market_days.csv").write_text("date,sp500,average_200,vix,vix3m\n" + months)
    header = "strategy,day,ticker,result,harsh,gap,dte,delta,iv_rank,theta,vega\n"
    (world.folder / "records/backtests.csv").write_text(header + "".join(f"dip-buyer,{t},38,0.2,75,4,-9\n" for t in trades))
    world.run("memory/brain.py")
    assert f"verdict: {verdict}" in (world.folder / "brain/Learnings/Dip buyer - Calm rise, rich options.md").read_text()


@covers("AC67")
def test_the_brain_knows_the_fund_its_agents_and_its_ideas(world: World) -> None:
    vault = learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 10)
    world.book["account"]["account_number"] = "PA3PRIVATE99"
    kept = {vault / "My notes" / "plan.md": "mine", vault / ".obsidian" / "app.json": "{}"}
    for path, text in kept.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
    rows = [{"id": "L90", "seats": ["risk-manager"], "lesson": "Dips keep dipping.", "evidence": "test", "strategies": ["dip-buyer"]},
            {"id": "L91", "seats": ["risk-manager"], "lesson": "Dips always bounce.", "evidence": "old test", "retired": "contradicted by L90"}]
    (world.folder / "records/lessons.jsonl").write_text("".join(json.dumps({"date": "2024-02-01", "enforced_by": None, **row}) + "\n" for row in rows))
    idea = {"id": "dip-buyer", "date": "2024-02-01", "sources": [{"title": "a paper", "url": "", "read": "in full"}], "claim": "dips pay",
            "rule": "buy dips", "status": "failed", "note": ""}
    (world.folder / "records/ideas.jsonl").write_text(json.dumps(idea) + "\n")
    assert world.run("memory/brain.py", "save-day").code == world.run("memory/brain.py", "save-day").code == world.run("memory/brain.py").code == 0
    assert (world.folder / "records/fund_days.csv").read_text().count(TODAY.isoformat()) == 1
    fund = (vault / "Fund.md").read_text()
    assert "$100,000" in fund and "$75,000" in fund and "$25,000" in fund and "$15,000" in fund
    seat = (vault / "Agents" / "risk-manager" / "risk-manager.md").read_text()
    active, retired = seat.split("## Retired lessons")
    assert "[[L90]]" in active and "[[L91]]" not in active and "contradicted by L90" in retired
    seats = {path.stem for path in (world.folder / ".claude/agents").glob("*.md")}
    assert seats <= {path.stem for path in (vault / "Agents").glob("*/*.md")}
    assert "[[Dip buyer]]" in (vault / "Ideas" / "dip-buyer.md").read_text()
    assert all(path.read_text() == text for path, text in kept.items())
    assert not any("PRIVATE99" in p.read_text() for folder in (vault, world.folder / "records") for p in folder.rglob("*") if p.is_file())


@covers("AC67")
def test_recall_is_short_and_leaves_out_retired_lessons(world: World) -> None:
    learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 400)
    with (world.folder / "records/lessons.jsonl").open("a") as lessons:
        lessons.write(json.dumps({"id": "L91", "date": "2024-02-01", "seats": [], "lesson": "Dips always bounce.",
                                  "evidence": "old", "retired": "wrong", "enforced_by": None}) + "\n")
    world.run("memory/brain.py")
    answer = world.run("memory/brain.py", "recall", "dips").text
    assert "Dips keep dipping" in answer and "Dip buyer" in answer and "always bounce" not in answer
    assert len(answer.split()) <= 400


@covers("AC67")
def test_a_note_says_when_harsh_costs_cover_fewer_trades(world: World) -> None:
    vault = learnings_vault(world, [*["2024-01-02,SPY,0.1,0.05,0.05"] * 10, *["2024-01-02,SPY,0.1,,0.05"] * 4])
    assert "10 of 14 trades" in (vault / "Learnings" / "Dip buyer - Calm rise, rich options.md").read_text()


@covers("AC68")
@pytest.mark.parametrize("seed", ["0", "1", "2", "3", "4", "5"])
def test_a_tie_between_expiries_always_picks_the_nearer(world: World, monkeypatch: pytest.MonkeyPatch, seed: str) -> None:
    monkeypatch.setenv("PYTHONHASHSEED", seed)
    world.list_ticker("SPY", days=36)
    nearer = world.book["tickers"]["SPY"]["options"]
    world.list_ticker("SPY", days=40)
    world.book["tickers"]["SPY"]["options"] |= nearer
    assert candidates(world.ping())["SPY"]["expiration"] == day(36)


@covers("AC69")
def test_the_brain_remembers_each_day_and_links_it_to_what_was_learned(world: World) -> None:
    vault = learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 10)
    lessons = [{"id": f"L9{i}", "date": f"2024-02-0{i}", "seats": ["risk-manager"], "lesson": "Dips keep dipping.", "evidence": "test",
                "strategies": ["dip-buyer"], "enforced_by": None} for i in (1, 5)]
    (world.folder / "records/lessons.jsonl").write_text("".join(json.dumps(row) + "\n" for row in lessons))
    idea = {"id": "dip-idea", "date": "2024-02-05", "sources": [{"title": "a paper", "url": "", "read": "in full"}],
            "claim": "dips pay", "rule": "buy dips", "status": "new", "note": ""}
    (world.folder / "records/ideas.jsonl").write_text(json.dumps(idea) + "\n")
    assert world.run("memory/brain.py").code == 0
    day_note = (vault / "Days" / "2024-02-05.md").read_text()
    assert all(link in day_note for link in ("[[L95]]", "[[dip-idea]]", "[[risk-manager]]", "[[2024-02-01]]"))
    lesson = (vault / "Agents" / "risk-manager" / "L95.md").read_text()
    assert all(link in lesson for link in ("[[2024-02-05]]", "[[risk-manager]]", "[[Dip buyer]]"))
    loop = (vault / "Brain.md").read_text()
    assert len(loop.split()) <= 200
    assert all(word in loop for word in ("Idea", "Test", "Learning", "Lesson", "Agent", "Trade"))


TREND_POT, TREND_COST = 44_000, 0.0005


def list_nasdaq(world: World, days: int, last_moves: list[float], leveraged_move: float = 0.03) -> None:
    prices, leveraged = [100.0], [50.0]
    for i in range(days - 1 - len(last_moves)):
        prices.append(prices[-1] * (1.02 if i % 2 else 0.985))
        leveraged.append(leveraged[-1])
    for move in last_moves:
        prices.append(prices[-1] * (1 + move))
        leveraged.append(leveraged[-1] * (1 + leveraged_move))
    for ticker, series in {"QQQ": prices, "TQQQ": leveraged}.items():
        world.list_ticker(ticker)
        world.book["tickers"][ticker]["bars"] = [{"t": day(i - 5 - 250) + "T05:00:00Z", "c": price} for i, price in enumerate(series)]


def trend_rows(world: World) -> list[dict[str, str]]:
    result = world.run("memory/trend.py")
    assert result.code == 0, result.text
    with (world.folder / "records/trend_days.csv").open() as file:
        return list(csv.DictReader(file))


def expected_share(world: World, rows_used: int) -> float:
    prices = [bar["c"] for bar in world.book["tickers"]["QQQ"]["bars"]][:rows_used]
    moves = [math.log(b / a) for a, b in itertools.pairwise(prices[-21:])]
    return min(1.0, 0.25 / (3 * math.sqrt(sum(m * m for m in moves) / 20 * 252)))


@covers("AC70")
def test_the_trend_test_earns_from_the_day_after_it_decides_and_sends_no_order(world: World) -> None:
    (world.folder / "records/trend_days.csv").unlink(missing_ok=True)
    list_nasdaq(world, 250, [])
    first, = trend_rows(world)
    share = expected_share(world, 250)
    assert 0 < share < 1
    assert float(first["share"]) == pytest.approx(share, abs=1e-4)
    assert float(first["value"]) == pytest.approx(TREND_POT * (1 - TREND_COST * share), abs=0.02)
    list_nasdaq(world, 252, [0.01, 0.01])
    rows = trend_rows(world)
    assert len(rows) == len(trend_rows(world)) == 3
    assert rows[0] == first
    gain, new_share = 1 + share * 0.03, expected_share(world, 251)
    assert float(rows[1]["value"]) == pytest.approx(float(first["value"]) * gain * (1 - TREND_COST * abs(new_share - share)), abs=1)
    assert float(rows[2]["held_value"]) == pytest.approx(TREND_POT * 1.01**2, rel=0.001)
    assert world.book["orders"] == []
    shown = web_data(world)["paper_rule"]
    assert f"{float(rows[2]['value']):,.0f}" in shown and f"{float(rows[2]['held_value']):,.0f}" in shown


@covers("AC70")
def test_the_trend_test_goes_to_cash_when_the_nasdaq_falls_below_its_average(world: World) -> None:
    (world.folder / "records/trend_days.csv").unlink(missing_ok=True)
    list_nasdaq(world, 250, [-0.5])
    row, = trend_rows(world)
    assert float(row["share"]) == 0 and float(row["value"]) == TREND_POT


@covers("AC70")
def test_the_trend_test_ends_for_good_after_losing_15000(world: World) -> None:
    (world.folder / "records/trend_days.csv").unlink(missing_ok=True)
    list_nasdaq(world, 250, [])
    trend_rows(world)
    list_nasdaq(world, 252, [0.01, 0.01], leveraged_move=-0.9)
    rows = trend_rows(world)
    ended = next(i for i, row in enumerate(rows) if float(row["value"]) <= TREND_POT - 15_000)
    assert float(rows[ended]["share"]) == 0 and rows[ended]["ended"] == "yes"
    list_nasdaq(world, 254, [0.01] * 4)
    assert len(trend_rows(world)) == len(rows[: ended + 1])
    assert "ended" in web_data(world)["paper_rule"]


def links_in(path: Path) -> set[str]:
    return set(re.findall(r"\[\[([^\]|#]+)", path.read_text()))


@covers("AC71")
def test_each_agent_has_a_separate_brain_under_the_manager(world: World) -> None:
    vault = learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 10)
    seats_of = {"L90": ["risk-manager"], "L91": ["portfolio-manager", "event-analyst"], "L92": ["risk-manager", "event-analyst"], "L93": ["portfolio-manager"]}
    lessons = [{"id": key, "date": "2024-02-01", "seats": seats, "lesson": f"Dips keep dipping {key}.", "evidence": "test", "enforced_by": None} for key, seats in seats_of.items()]
    (world.folder / "records/lessons.jsonl").write_text("".join(json.dumps(row) + "\n" for row in lessons))
    work = {"date": "2024-02-01", "seat": "risk-manager", "task": "Check the dips", "outcome": "success", "next_time": "check twice"}
    (world.folder / "records/ledger.jsonl").write_text(json.dumps(work) + "\n")
    assert world.run("memory/brain.py").code == 0
    agents, manager = vault / "Agents", "portfolio-manager"
    seats = {folder.name for folder in agents.iterdir()}
    assert {"risk-manager", "event-analyst", manager} <= seats
    assert (agents / "risk-manager" / "L90.md").exists() and (agents / "event-analyst" / "L91.md").exists()
    assert (vault / "Lessons" / "L92.md").exists() and (vault / "Lessons" / "L93.md").exists()
    assert seats - {manager} <= links_in(agents / manager / f"{manager}.md")
    owner = {path.stem: path.parent.name for path in agents.glob("*/*.md")}
    for path in agents.glob("*/*.md"):
        assert {owner[link] for link in links_in(path) if link in owner} <= {path.parent.name, manager} or path.parent.name == manager
    for seat in seats - {manager}:
        assert manager in links_in(agents / seat / f"{seat}.md")
    risk = (agents / "risk-manager" / "risk-manager.md").read_text()
    assert "Dips keep dipping L92" in risk and "[[L92]]" not in risk
    assert any("check twice" in path.read_text() for path in (agents / "risk-manager").glob("*.md"))
    answer = world.run("memory/brain.py", "recall", "--seat", "risk-manager", "dips").text
    assert "L90" in answer and "L92" in answer and "L91" not in answer
    canvas = json.loads((vault / "Firm.canvas").read_text())
    top = next(node for node in canvas["nodes"] if node.get("file", "").endswith(f"/{manager}.md"))
    below = {node["id"]: Path(node["file"]).stem for node in canvas["nodes"] if node.get("file", "").startswith("Agents/") and node["y"] > top["y"]}
    assert {below[edge["toNode"]] for edge in canvas["edges"] if edge["fromNode"] == top["id"]} == seats - {manager}


def write_lessons(world: World, *lessons: dict[str, Any]) -> None:
    common = {"date": "2027-02-01", "seats": ["risk-manager"], "evidence": "test", "enforced_by": None}
    (world.folder / "records/lessons.jsonl").write_text("".join(json.dumps({**common, "lesson": f"Dips keep dipping {row['id']}.", **row}) + "\n" for row in lessons))


TRUSTED = {"status": "trusted", "proof": ["funds-trend-01"], "proposed_by": "risk-manager", "challenged_by": "quant-researcher", "retest": "2099-01-01"}


@covers("AC72")
@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({}, ""),
        ({"proof": []}, "proof"),
        ({"proof": ["no-such-experiment"]}, "proof"),
        ({"challenged_by": "risk-manager"}, "challenge"),
        ({"challenged_by": None}, "challenge"),
        ({"retest": None}, "retest"),
        ({"retest": None, "enforced_by": "trading/vrp.py"}, ""),
        ({"status": "trial", "challenged_by": None, "retest": None}, ""),
        ({"date": "2026-12-20", "proof": []}, ""),
    ],
)
def test_a_lesson_needs_real_proof_and_a_challenge_from_another_agent(world: World, change: dict[str, Any], problem: str) -> None:
    learnings_vault(world, [])
    write_lessons(world, {"id": "L95", **TRUSTED, **change})
    result = world.run("memory/brain.py", "check")
    assert (result.code != 0) == bool(problem)
    assert not problem or ("L95" in result.text and problem in result.text)


@covers("AC72")
def test_the_gate_runs_the_lesson_check() -> None:
    result = subprocess.run([sys.executable, "memory/brain.py", "check"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "lesson_problems" in (ROOT / "quality/gate.py").read_text()


@covers("AC72")
def test_recall_hides_lessons_on_trial_and_marks_those_due_for_retest(world: World) -> None:
    vault = learnings_vault(world, [])
    write_lessons(world, {"id": "L95", **TRUSTED}, {"id": "L96", **TRUSTED, "status": "trial"}, {"id": "L97", **TRUSTED, "retest": "2026-01-01"})
    assert world.run("memory/brain.py").code == 0
    answer = world.run("memory/brain.py", "recall", "dips").text
    assert "dipping L95" in answer and "dipping L96" not in answer
    assert "due for retest" in answer.split("dipping L97")[0].splitlines()[-1] + answer.split("dipping L97")[1].splitlines()[0]
    seat = (vault / "Agents" / "risk-manager" / "risk-manager.md").read_text()
    assert "[[L96]]" in seat.split("## On trial")[1].split("## ")[0] and "[[L96]]" not in seat.split("## On trial")[0]
    due = (vault / "Home.md").read_text().split("## Due for retest")[1].split("## ")[0]
    assert "[[L97]]" in due and "[[L95]]" not in due


@covers("AC73")
def test_a_learning_links_only_to_the_stocks_that_mattered_most(world: World) -> None:
    counts = {"SPY": 9, "GLD": 7, "TLT": 5, "QQQ": 1}
    trades = [f"2024-01-02,{ticker},0.1,0.05,0.05" for ticker, count in counts.items() for _ in range(count)]
    learnings_vault(world, trades)
    with (world.folder / "records/stocks.csv").open("a") as stocks:
        stocks.write("QQQ,Index fund\n")
    assert world.run("memory/brain.py").code == 0
    vault, title = world.folder / "brain", "Dip buyer - Calm rise, rich options"
    learning = vault / "Learnings" / f"{title}.md"
    assert {"SPY", "GLD", "TLT"} <= links_in(learning) and "QQQ" not in links_in(learning) and "QQQ" in learning.read_text()
    assert title in links_in(vault / "Stocks" / "SPY.md") and title not in links_in(vault / "Stocks" / "QQQ.md")


@covers("AC73")
def test_two_ideas_from_one_paper_share_its_source_note(world: World) -> None:
    vault = learnings_vault(world, [])
    paper = {"title": "Dips and prices 2020", "url": "https://example.org/dips", "read": "search summary only"}
    ideas = [{"id": f"dip-{n}", "date": "2024-02-01", "sources": [paper], "claim": "dips pay", "rule": "buy dips", "status": "new", "note": ""} for n in ("one", "two")]
    (world.folder / "records/ideas.jsonl").write_text("".join(json.dumps(row) + "\n" for row in ideas))
    assert world.run("memory/brain.py").code == 0
    note, = (vault / "Sources").glob("*.md")
    assert {"dip-one", "dip-two"} <= links_in(note)
    assert "https://example.org/dips" in note.read_text() and "search summary only" in note.read_text()
    assert note.stem in links_in(vault / "Ideas" / "dip-one.md")


IDEA = {"id": "calm-dips", "date": "2027-02-01", "sources": [{"title": "A paper", "url": "", "read": "in full"}], "claim": "dips pay", "rule": "buy dips",
        "status": "new", "note": ""}


def add_record(world: World, kind: str, text: str) -> Result:
    path = world.folder / "answer.txt"
    path.write_text(text)
    return world.run("memory/standard.py", "add", kind, str(path))


@covers("AC74")
def test_the_same_answer_in_any_layout_is_saved_the_same_way(world: World) -> None:
    ideas = world.folder / "records/ideas.jsonl"
    untidy = {"note": "", **dict(reversed(IDEA.items())), "claim": "  dips pay \n", "date": "2027-02-01T10:00:00Z"}
    layouts = [json.dumps(IDEA), json.dumps(untidy, indent=4), f"Here is my answer:\n```json\n{json.dumps(untidy)}\n```\nHope it helps {{smile}}."]
    saved = []
    for text in layouts:
        ideas.write_text("")
        assert add_record(world, "idea", text).code == 0
        saved.append(ideas.read_text())
    assert saved[0] == saved[1] == saved[2] == json.dumps(IDEA) + "\n"


@covers("AC74")
@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (json.dumps({**IDEA, "status": "great"}), "status"),
        (json.dumps({**IDEA, "confidence": 90}), "confidence"),
        (json.dumps({k: v for k, v in IDEA.items() if k != "rule"}), "rule"),
        (json.dumps({**IDEA, "claim": 7}), "claim"),
        (json.dumps({**IDEA, "claim": "  "}), "claim"),
        (json.dumps({**IDEA, "date": "2/1/27"}), "date"),
        (json.dumps({**IDEA, "date": "2027-02-31"}), "date"),
        (json.dumps(IDEA) + json.dumps({**IDEA, "claim": "other"}), "more than one"),
        (json.dumps(IDEA)[:-1] + ', "claim": "other"}', "claim"),
        (json.dumps({**IDEA, "note": float("nan")}), "NaN"),
        ("I could not decide.", "no JSON"),
    ],
)
def test_an_answer_that_needs_guessing_is_refused_and_nothing_is_saved(world: World, text: str, problem: str) -> None:
    ideas = world.folder / "records/ideas.jsonl"
    before = ideas.read_text()
    result = add_record(world, "idea", text)
    assert result.code != 0 and problem in result.text
    assert ideas.read_text() == before


@covers("AC74")
def test_a_record_with_an_id_already_used_is_refused(world: World) -> None:
    assert add_record(world, "idea", json.dumps(IDEA)).code == 0
    result = add_record(world, "idea", json.dumps({**IDEA, "claim": "other"}))
    assert result.code != 0 and "calm-dips" in result.text


@covers("AC74")
@pytest.mark.parametrize("name", ["records/ideas.jsonl", "records/lessons.jsonl", "records/ledger.jsonl", "records/experiments.json",
                                  "records/strategies.json", "config/events.json"])
def test_the_check_names_a_badly_formed_record_in_every_file(world: World, name: str) -> None:
    assert world.run("memory/standard.py", "check").code == 0
    path = world.folder / name
    text = path.read_text()
    first = text.index('": "') + 4
    path.write_text(text[: first - 1] + "7" + text[text.index('"', first) + 1 :])
    result = world.run("memory/standard.py", "check")
    assert result.code != 0 and name in result.text


@covers("AC74")
def test_the_gate_runs_the_record_check() -> None:
    assert "record_problems" in (ROOT / "quality/gate.py").read_text()


def refused(world: World) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (world.folder / "records/refused.jsonl").read_text().splitlines()]


def refuse_spy(world: World, reason: str) -> dict[str, Any]:
    """The manager refuses one SPY trade, and the record is moved to yesterday so it can be followed today."""
    (world.folder / "records/refused.jsonl").write_text("")
    world.list_ticker("SPY")
    world.ping()
    world.decide("SPY", decision="VETO", veto_reasons=[reason])
    row, = refused(world)
    (world.folder / "records/refused.jsonl").write_text(json.dumps({**row, "date": day(-1)}) + "\n")
    return row


@covers("AC75")
def test_a_refused_trade_is_recorded_once_with_the_lesson_that_refused_it(world: World) -> None:
    row = refuse_spy(world, "L18 says no")
    assert (row["ticker"], row["short_strike"], row["long_strike"], row["expiry"], row["reason"]) == ("SPY", 87, 82, day(DAYS_TO_EXPIRY), "L18")
    assert row["credit"] > 0 and row["date"] == TODAY.isoformat() and not row.get("closed")
    world.decide("SPY", decision="VETO", veto_reasons=["again"])
    assert len([r for r in refused(world) if r["date"] == TODAY.isoformat()]) <= 1


@covers("AC75")
@pytest.mark.parametrize(("close_cost", "rule", "money"), [(0.1, "TAKE_PROFIT", "missed"), (4.5, "STOP_LOSS", "saved")])
def test_a_refused_trade_is_followed_to_its_exit_and_then_never_changes(world: World, close_cost: float, rule: str, money: str) -> None:
    row = refuse_spy(world, "L18 says no")
    world.quote(row["short_symbol"], close_cost + 0.49, close_cost + 0.51)
    world.quote(row["long_symbol"], 0.49, 0.51)
    assert world.run("memory/brain_score.py", "follow").code == 0
    done, = refused(world)
    assert done["rule"] == rule and done["closed"] == TODAY.isoformat()
    assert done["result"] < (row["credit"] - close_cost) * 100 and (done["result"] > 0) == (money == "missed")
    world.quote(row["short_symbol"], 2.0, 2.1)
    world.run("memory/brain_score.py", "follow")
    assert refused(world) == [done]
    summary = world.run("memory/brain_score.py", "summary").text
    assert "L18" in summary and money in summary and "too few to judge" in summary
    assert not world.desk_orders()


@covers("AC75")
def test_a_refused_trade_waits_when_there_is_no_quote_or_it_is_the_same_day(world: World) -> None:
    row = refuse_spy(world, "too close to the news")
    del world.book["tickers"]["SPY"]["options"][row["short_symbol"]]
    before = refused(world)
    assert world.run("memory/brain_score.py", "follow").code == 0
    assert refused(world) == before
    (world.folder / "records/refused.jsonl").write_text(json.dumps(row) + "\n")
    world.quote(row["short_symbol"], 0.5, 0.52)
    world.quote(row["long_symbol"], 0.45, 0.47)
    world.run("memory/brain_score.py", "follow")
    assert not refused(world)[0].get("closed")


@covers("AC76")
def test_the_brain_score_note_counts_new_and_repeated_mistakes(world: World) -> None:
    vault = learnings_vault(world, [])
    (world.folder / "records/mistakes.jsonl").write_text("")
    mistakes = [("M1", "2024-03-05", "L90"), ("M2", "2024-03-09", None), ("M3", "2024-04-02", "L90")]
    for key, date, warned_by in mistakes:
        assert add_record(world, "mistake", json.dumps({"id": key, "date": date, "what": f"Bought a dip {key}.", "warned_by": warned_by})).code == 0
    for warned_by, date in (("L90", "2024-02-01"), ("L77", "2024-03-01")):
        result = add_record(world, "mistake", json.dumps({"id": "M9", "date": date, "what": "Again.", "warned_by": warned_by}))
        assert result.code != 0 and "warned_by" in result.text
    assert world.run("memory/brain.py").code == 0
    note = (vault / "Brain score.md").read_text()
    assert "2024-03: 1 new, 1 repeated" in note and "2024-04: 0 new, 1 repeated" in note
    assert "[[L90]]" in note


@covers("AC77")
def test_an_approved_trade_needs_a_brain_search_for_its_ticker_that_day(world: World) -> None:
    world.list_ticker("SPY")
    assert "fund.py brain recall SPY" in world.ping().text
    result = world.decide("SPY", search_brain=False)
    assert "NO TRADE" in result.text and "python3 fund.py brain recall SPY" in result.text and not world.desk_orders()
    world.run("memory/brain.py", "recall", "QQQ")
    assert "NO TRADE" in world.decide("SPY", search_brain=False).text and not world.desk_orders()
    world.decide("SPY")
    assert len(world.desk_orders()) == 1


@covers("AC77")
def test_yesterdays_search_does_not_count_and_a_blocked_log_still_answers(world: World) -> None:
    world.list_ticker("SPY")
    world.ping()
    log = world.folder / "state/metrics/recall.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"time": day(-1) + "T15:40:00-05:00", "words": ["SPY"]}) + "\n")
    assert "NO TRADE" in world.decide("SPY", search_brain=False).text
    log.unlink()
    log.mkdir()
    answer = world.run("memory/brain.py", "recall", "SPY")
    assert answer.code == 0 and "SPY" in answer.text


@covers("AC77")
def test_an_exit_needs_no_brain_search(world: World) -> None:
    world.list_ticker("SPY")
    world.hold_spread("SPY", close_cost=0.2)
    world.ping()
    assert not (world.folder / "state/metrics/recall.jsonl").exists()
    assert world.book["orders"]


@covers("AC123")
def test_an_approved_trade_needs_the_risk_helpers_review(world: World) -> None:
    world.list_ticker("SPY")
    printed = world.ping().text
    assert "challenge_trade" in printed and "risk_review" in printed
    for missing in (..., None):
        refused = world.decide("SPY", risk_review=missing)
        assert "NO TRADE" in refused.text and "challenge_trade" in refused.text and not world.desk_orders()
    world.decide("SPY")
    assert len(world.desk_orders()) == 1


@covers("AC123")
@pytest.mark.parametrize("verdict", ["VETO", "ASK", "NONE"])
def test_an_objection_stops_the_trade_until_the_manager_answers_it(world: World, verdict: str) -> None:
    world.list_ticker("SPY")
    world.ping()
    review = {"by": "test-model", "verdict": verdict, "reason": "the gap is wide", "manager_reply": None}
    for silent in (None, "", "  "):
        refused = world.decide("SPY", risk_review={**review, "manager_reply": silent})
        assert "NO TRADE" in refused.text and "the gap is wide" in refused.text and not world.desk_orders()
    world.decide("SPY", risk_review={**review, "manager_reply": "the gap closed at noon"})
    assert len(world.desk_orders()) == 1
    kept = json.dumps(decision_records(world), default=str)
    assert "the gap is wide" in kept and "the gap closed at noon" in kept


@covers("AC123")
def test_a_pass_overrides_nothing_and_a_refusal_needs_no_review(world: World) -> None:
    world.list_ticker("SPY")
    world.ping()
    assert "NO TRADE" in world.decide("SPY", short_strike=1).text
    refusal = world.decide("SPY", decision="VETO", veto_reasons=["news"], risk_review=...)
    assert "challenge_trade" not in refusal.text and not world.desk_orders()


@covers("AC123")
def test_a_close_waits_for_no_review(world: World) -> None:
    world.list_ticker("SPY")
    world.hold_spread("SPY", close_cost=0.2)
    world.ping()
    assert world.book["orders"]


RULE = {"date": "2024-02-01", "seats": ["portfolio-manager"], "enforced_by": None, "status": "trusted", "evidence": "a replay", "proof": ["desk-replay-01"],
        "proposed_by": "quant-researcher", "challenged_by": "risk-manager", "retest": "2099-01-21", "strategies": ["putspread-daily-01"]}


def save_lessons(world: World, rows: list[dict[str, Any]]) -> Path:
    path = world.folder / "records/lessons.jsonl"
    path.write_text("".join(json.dumps({**RULE, **row}) + "\n" for row in rows))
    return path


@covers("AC78")
def test_a_ticker_search_opens_with_the_rules_for_any_trade(world: World) -> None:
    save_lessons(world, [
        {"id": "L81", "lesson": "Veto all owls."},
        {"id": "L82", "lesson": "Veto all foxes.", "status": "trial", "challenged_by": None},
        {"id": "L83", "lesson": "Veto all hares.", "retired": "wrong"},
        {"id": "L84", "lesson": "Veto all deer.", "seats": ["risk-manager"]},
        {"id": "L85", "lesson": "Veto all bears.", "enforced_by": "code"},
        {"id": "L86", "lesson": "Veto all crows.", "strategies": []},
        {"id": "L87", "lesson": "Veto all wolves."},
    ])
    for words in (["SPY"], ["is", "SPY", "a", "good", "put", "spread", "today"]):
        opening = world.run("memory/brain.py", "recall", *words).text.split("\n== ")[0]
        assert "Veto all owls." in opening and "Veto all wolves." in opening
        assert not any(animal in opening for animal in ("foxes", "hares", "deer", "bears", "crows"))
    assert world.run("memory/brain.py", "recall", "expiry").text.startswith("== ")


@covers("AC79")
def test_saving_over_a_lesson_replaces_it_in_place(world: World) -> None:
    path = save_lessons(world, [{"id": key, "lesson": f"Lesson {key}."} for key in ("L81", "L82", "L83")])
    before = path.read_text().splitlines()
    answer = world.folder / "answer.txt"
    answer.write_text(json.dumps({**RULE, "id": "L82", "lesson": "A better lesson."}))
    assert world.run("memory/standard.py", "replace", "lesson", str(answer)).code == 0
    after = path.read_text().splitlines()
    assert [json.loads(row)["id"] for row in after] == ["L81", "L82", "L83"]
    assert json.loads(after[1])["lesson"] == "A better lesson." and (after[0], after[2]) == (before[0], before[2])
    answer.write_text(json.dumps({**RULE, "id": "L99", "lesson": "Nobody knows me."}))
    result = world.run("memory/standard.py", "replace", "lesson", str(answer))
    assert result.code != 0 and "L99" in result.text and path.read_text().splitlines() == after


def watch(world: World) -> dict[str, Any]:
    result = world.run("trading/watch.py")
    assert result.code == 0, result.text
    return dict(json.loads(result.text))


@covers("AC80")
@pytest.mark.parametrize(("cost", "days", "rule"), [(0.8, 20, None), (0.2, 20, "TAKE_PROFIT"), (2.9, 20, "STOP_LOSS"), (0.8, 5, "DTE_EXIT")])
def test_the_watch_reports_what_is_due_and_never_trades(world: World, cost: float, days: int, rule: str | None) -> None:
    world.hold_spread("SPY", close_cost=cost, days=days)
    before = json.dumps(world.book["positions"])
    seen = watch(world)
    assert (seen["market_open"], seen["spreads"], seen["alarms"]) == (True, 1, [])
    assert [(d["ticker"], d["rule"]) for d in seen["due"]] == ([("SPY", rule)] if rule else [])
    assert all(d["why"] for d in seen["due"])
    assert not world.book["orders"] and json.dumps(world.book["positions"]) == before


@covers("AC80")
def test_nothing_is_due_while_the_market_is_closed(world: World) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.book["clock"]["is_open"] = False
    seen = watch(world)
    assert (seen["market_open"], seen["spreads"], seen["due"], seen["alarms"]) == (False, 1, [], [])


@covers("AC80")
def test_an_uncovered_leg_and_a_missing_price_are_alarms(world: World) -> None:
    world.hold_leg(occ("SPY", 20, "P", 87), -1, 1.5)
    assert "SPY" in " ".join(watch(world)["alarms"])
    world.book["positions"].pop()
    world.hold_spread("SPY", close_cost=0.8)
    world.quote(occ("SPY", 20, "P", 87), 0, 0)
    seen = watch(world)
    assert "SPY" in " ".join(seen["alarms"]) and not seen["due"]


AWS_RUN = """
import io, json, os, sys, types
kept, returned = {}, []
import boto3
secret = json.dumps({"id": "fake-id-123", "key": "fake-key-456"})
class Client:
    def get_secret_value(self, SecretId): return {"SecretString": secret}
    def put_object(self, Bucket, Key, Body, **_):
        if os.environ.get("STORAGE_DOWN"): raise OSError("storage is down")
        kept[Key] = Body if isinstance(Body, bytes) else Body.encode() if isinstance(Body, str) else Body.read()
    def get_object(self, Bucket, Key, **_):
        with open(os.path.join(os.environ["STORE"], Key), "rb") as file: return {"Body": io.BytesIO(file.read())}
sys.modules["boto3"] = types.SimpleNamespace(client=lambda *a, **k: Client(), resource=boto3.resource)
boxes = json.load(open(sys.argv[1]))["Resources"]
secret_id = os.environ.pop("SECRET_ID")
def call(name, event):
    given = boxes[name]["Properties"]["Environment"]["Variables"]
    for key in ("JOB", "PUBLISHER", "SECRET_ID"): os.environ.pop(key, None)
    if "JOB" in given: os.environ["JOB"] = given["JOB"]
    if "PUBLISHER" in given: os.environ["PUBLISHER"] = given["PUBLISHER"]["Ref"]
    if "SECRET_ID" in given: os.environ["SECRET_ID"] = secret_id
    space = {"__name__": "index"}
    exec(compile(boxes[name]["Properties"]["Code"]["ZipFile"], "index.py", "exec"), space)
    return space["handler"](event, None)
called, failures, ran = [], [], []
def invoke(FunctionName, InvocationType, Payload=b"{}"):
    assert InvocationType == "Event"
    called.append((FunctionName, json.loads(Payload)))
    return {"StatusCode": 202}
Client.invoke = staticmethod(invoke)
for event in json.loads(sys.argv[2]):
    said = []
    for name in ("ExitWatcher", "Recorder"):
        queue = [(name, event)]
        while queue:
            name, asked = queue.pop(0)
            ran.append(name)
            try: said.append(call(name, asked))
            except Exception as e: failures.append(str(e) or type(e).__name__)
            queue += called
            called.clear()
    returned.append(" ".join(s for s in said if s) or None)
print(json.dumps({"returned": returned, "failed": failures[0] if failures else "", "kept": sorted(kept), "ran": ran}))
"""
SCHEDULED = {"source": "schedule"}


def aws_run(world: World, folder: Path, *events: dict[str, Any], storage_down: bool = False, tables_down: bool = False, page_down: bool = False,
            bill_down: bool = False, learnings: str = "stored", page_busy: int = 0) -> dict[str, Any]:
    """Runs each function of the AWS setup file with only the settings its box gives it, with the fund's copy standing in for the published code."""
    world.save()
    before = raised(world)
    store = folder / "store/learnings/learnings.tar.gz"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.unlink(missing_ok=True)
    if learnings == "broken":
        store.write_bytes(b"not a packed file")
    if learnings == "stored" and (world.folder / "records").exists():
        shutil.make_archive(str(store).removesuffix(".tar.gz"), "gztar", world.folder, "records")
    public = folder / "public/fund"
    shutil.rmtree(public, ignore_errors=True)
    shutil.copytree(world.folder, public, ignore=shutil.ignore_patterns("records", "brain"))
    published = shutil.make_archive(str(folder / "published"), "gztar", public.parent, "fund")
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "tests/e2e/fake_exchange"), "FAKE_EXCHANGE_BOOK": str(world.book_path), "SECRET_ID": "secret",
                   "BUCKET": "bucket", "STORE": str(folder / "store"),
                   "STORAGE_DOWN": "yes" if storage_down else "", "TABLES_DOWN": "yes" if tables_down else "", "PAGE_DOWN": "yes" if page_down else "",
                   "BILL_DOWN": "yes" if bill_down else "", "PAGE_BUSY": str(page_busy),
                   "CODE_URL": Path(published).as_uri(), "WORK_FOLDER": str(folder / "work")}
    command = [sys.executable, "-c", AWS_RUN, str(ROOT / "cloud/exit-watch.json"), json.dumps(events)]
    done = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "fake-id-123" not in done.stdout + done.stderr and "fake-key-456" not in done.stdout + done.stderr
    world.book = json.loads(world.book_path.read_text())
    result = dict(json.loads(done.stdout.splitlines()[-1]))
    alerts = [row for key, row in raised(world).items() if key not in before]
    assert not any(secret in json.dumps(alerts) for secret in ("fake-id-123", "fake-key-456", "signed=secret"))
    return {**result, "sent": [{"Message": row["text"]} for row in alerts]}


def raised(world: World) -> dict[str, Any]:
    path = world.book_path.with_name("tables.json")
    return dict(json.loads(path.read_text()).get("fund-alerts", {})) if path.exists() else {}


def closing(world: World, on: bool) -> None:
    path = world.folder / "cloud/settings.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "close": on}))


@covers("AC81")
def test_aws_raises_one_alert_when_a_spread_is_due(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=False)
    result = aws_run(world, tmp_path, SCHEDULED, SCHEDULED)
    mail, = result["sent"]
    assert not result["failed"] and "SPY" in mail["Message"] and "TAKE_PROFIT" in mail["Message"]


@covers("AC81")
def test_aws_raises_nothing_when_quiet_and_a_test_says_it_works(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.8)
    world.set_minutes_to_close(MIDDAY)
    quiet = aws_run(world, tmp_path, SCHEDULED)
    assert (quiet["sent"], quiet["failed"]) == ([], "")
    result = aws_run(world, tmp_path, {"key1": "value1"}, {"key1": "value1"})
    assert not result["sent"] and all("works" in line for line in result["returned"]) and len(result["returned"]) == 2


@covers("AC81")
def test_a_failed_check_fails_the_aws_run(world: World, tmp_path: Path) -> None:
    (world.folder / "config/desk.json").write_text("broken")
    assert aws_run(world, tmp_path, SCHEDULED)["failed"]


@covers("AC81")
def test_the_aws_setup_file_is_current_and_holds_no_secret() -> None:
    path = ROOT / "cloud/exit-watch.json"
    before = path.read_text()
    setup = json.loads(before)
    assert subprocess.run([sys.executable, "cloud/aws_setup.py", "check"], cwd=ROOT, capture_output=True).returncode == 0
    assert setup["Parameters"]["AlpacaSecretKey"]["NoEcho"] is True and setup["Parameters"]["AlpacaKeyId"]["NoEcho"] is True
    assert not any("Default" in setup["Parameters"][name] for name in ("AlpacaSecretKey", "AlpacaKeyId"))
    kinds = {r["Type"] for r in setup["Resources"].values()}
    assert {"AWS::Lambda::Function", "AWS::S3::Bucket", "AWS::SecretsManager::Secret", "AWS::Scheduler::Schedule"} <= kinds
    assert not kinds & {"AWS::SNS::Topic", "AWS::CloudWatch::Alarm"} and "mail" not in before.lower()


def allowed_tables(role: str) -> set[tuple[str, str]]:
    """(action, table) pairs a role may use; every table must be named by its own box in the setup file."""
    setup = json.loads((ROOT / "cloud/exit-watch.json").read_text())["Resources"]
    found = set()
    for statement in setup[role]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]:
        actions = [a for a in ([statement["Action"]] if isinstance(statement["Action"], str) else statement["Action"]) if a.startswith("dynamodb:")]
        for target in (statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]) if actions else []:
            box, attribute = target["Fn::GetAtt"]
            assert attribute == "Arn"
            found |= {(action, setup[box]["Properties"]["TableName"]) for action in actions}
    return found


def used_tables(world: World, job: str = "") -> set[tuple[str, str]]:
    return {(c["action"], c["name"]) for c in aws_calls(world, "table") if c["job"] == job}


@covers("AC133", "AC134")
def test_each_function_may_use_exactly_the_tables_it_uses(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    closed_put_spread(world)
    filled_t_bills(world, "10000")
    paper_trades(world)
    missed_trade(world)
    from_private_state(world)
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=False)
    monkeypatch.setenv("ROW_LOST", "fund-expenses order-2")
    aws_run(world, tmp_path, TEST_RUN)
    shutil.rmtree(tmp_path / "work")
    aws_run(world, tmp_path, TEST_RUN, page_down=True)
    for job, role in (("watch", "ExitWatcherRole"), ("record", "RecorderRole"), ("publish", "PublisherRole")):
        assert used_tables(world, job) == allowed_tables(role), role


def may(role: str) -> str:
    setup = json.loads((ROOT / "cloud/exit-watch.json").read_text())["Resources"]
    return json.dumps(setup[role]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"])


@covers("AC133", "AC134")
def test_each_function_may_do_only_its_own_job() -> None:
    setup = json.loads((ROOT / "cloud/exit-watch.json").read_text())["Resources"]
    watcher, recorder, publisher = (may(f"{name}Role") for name in ("ExitWatcher", "Recorder", "Publisher"))
    assert allowed_tables("ExitWatcherRole") == {("dynamodb:PutItem", "fund-alerts")} and "s3:" not in watcher and "ce:" not in watcher
    assert "secretsmanager" in watcher and "secretsmanager" in recorder and "secretsmanager" not in publisher
    assert "Keys" not in json.dumps(setup["Publisher"]) and {action for action, _ in allowed_tables("PublisherRole")} == {"dynamodb:Scan", "dynamodb:PutItem"}
    assert '"${Page.Arn}/*"' in publisher and "amplify" not in watcher + recorder and "s3:" not in publisher
    for role in (watcher, recorder):
        invoke, = [s for s in json.loads(role) if s["Action"] == "lambda:InvokeFunction"]
        assert invoke["Resource"] == {"Fn::GetAtt": ["Publisher", "Arn"]}
    assert "lambda:InvokeFunction" not in publisher and not {"Checker", "CheckerRole"} & set(setup)


@covers("AC134")
def test_the_watcher_starts_every_five_minutes_and_the_recorder_every_market_hour() -> None:
    setup = json.loads((ROOT / "cloud/exit-watch.json").read_text())["Resources"]
    started = {box["Properties"]["Target"]["Arn"]["Fn::GetAtt"][0]: box["Properties"] for box in setup.values() if box["Type"] == "AWS::Scheduler::Schedule"}
    assert set(started) == {"ExitWatcher", "Recorder"} and started["ExitWatcher"]["ScheduleExpression"] == "rate(5 minutes)"
    assert started["Recorder"]["ScheduleExpression"] == "cron(45 9-16 ? * MON-FRI *)" and started["Recorder"]["ScheduleExpressionTimezone"] == "America/New_York"


@covers("AC134")
def test_a_broken_record_or_page_never_stops_a_close(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    (world.folder / "reporting/fund_tables.py").write_text("raise SystemExit('broken')")
    (world.folder / "reporting/publish_page.py").write_text("raise SystemExit('broken')")
    result = aws_run(world, tmp_path, SCHEDULED)
    assert option_orders(world)[0]["status"] == "filled" and any("tables were not written" in m["Message"] for m in result["sent"])


@covers("AC136")
@pytest.mark.parametrize("job", [[], [""], ["everything"], ["watch", "record"]])
def test_a_task_without_one_known_job_does_nothing_and_fails(world: World, job: list[str]) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    done = world.run("cloud/tasks.py", "schedule", *job)
    assert done.code != 0 and all(name in done.text for name in ("watch", "record", "publish"))
    assert not option_orders(world) and not aws_calls(world, "table") and not aws_calls(world, "published")


@covers("AC134")
def test_a_failed_record_never_hides_a_failed_watcher(world: World, tmp_path: Path) -> None:
    (world.folder / "config/desk.json").write_text("broken")
    told = [m["Message"] for m in aws_run(world, tmp_path, SCHEDULED)["sent"]]
    assert all(any(f"The {job} job failed" in text for text in told) for job in ("watch", "record"))


@covers("AC134")
def test_the_page_is_published_after_a_save_and_after_a_new_alert_only(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=False)
    first = aws_run(world, tmp_path, SCHEDULED)
    again = aws_run(world, tmp_path, SCHEDULED)
    assert first["ran"] == ["ExitWatcher", "Publisher", "Recorder", "Publisher"] and again["ran"] == ["ExitWatcher", "Recorder"]


@covers("AC81")
def test_the_published_code_brings_its_own_time_zone() -> None:
    environment = {**os.environ, "PYTHONTZPATH": str(ROOT / "cloud/zoneinfo")}
    code = "import zoneinfo; assert zoneinfo.TZPATH == (__import__('os').environ['PYTHONTZPATH'],); zoneinfo.ZoneInfo('America/New_York')"
    assert subprocess.run([sys.executable, "-c", code], env=environment, capture_output=True).returncode == 0


@covers("AC81")
@pytest.mark.parametrize(("status", "words"), [(401, "refused the keys"), (500, "HTTP 500")])
def test_a_web_page_from_the_broker_becomes_one_readable_line(status: int, words: str) -> None:
    code = "import sys; sys.path.insert(0, '.'); from trading import watch; from trading.alpaca import AlpacaError; "
    code += f"print(watch.refusal(AlpacaError({status}, '<html>\\r\\n<h1>Sorry</h1>\\r\\n</html>', 'https://paper/v2/clock')))"
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    line, = done.stdout.splitlines()
    assert words in line and "<" not in line


def option_orders(world: World) -> list[dict[str, Any]]:
    return [o for o in world.book["orders"] if o.get("legs")]


@covers("AC82")
def test_aws_closes_a_due_spread_and_only_that(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    reserve = dict(world.book["positions"][0])
    result = aws_run(world, tmp_path, SCHEDULED, SCHEDULED)
    order, = option_orders(world)
    assert {leg["position_intent"] for leg in order["legs"]} == {"buy_to_close", "sell_to_close"}
    assert world.book["positions"] == [reserve] and not result["failed"]
    mail, = result["sent"]
    assert "closed" in mail["Message"].lower() and "SPY" in mail["Message"] and "TAKE_PROFIT" in mail["Message"]


@covers("AC82")
@pytest.mark.parametrize(("on", "market_open", "cost"), [(False, True, 0.2), (True, False, 0.2), (True, True, 0.8)])
def test_aws_places_no_order_when_off_closed_or_not_due(world: World, tmp_path: Path, on: bool, market_open: bool, cost: float) -> None:
    world.hold_spread("SPY", close_cost=cost)
    world.set_minutes_to_close(MIDDAY)
    world.book["clock"]["is_open"] = market_open
    closing(world, on=on)
    assert not aws_run(world, tmp_path, SCHEDULED)["failed"] and not world.book["orders"]


def leave_order(world: World, client_id: str, minutes_old: int) -> None:
    """An unfilled order on the held SPY legs, as an earlier run would leave it."""
    sent_at = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes_old)).isoformat()
    legs = [{"symbol": occ("SPY", 20, "P", strike), "side": side, "position_intent": f"{side}_to_close"} for strike, side in ((87, "buy"), (82, "sell"))]
    world.book["orders"].append({"id": f"order-{len(world.book['orders'])}", "client_order_id": client_id, "status": "new", "submitted_at": sent_at, "created_at": sent_at,
                                 "qty": "1", "limit_price": "0.01", "filled_qty": "0", "filled_avg_price": None, "legs": legs})


@covers("AC83")
@pytest.mark.parametrize("client_id", ["DESK-X-SPY-1", "AWS-X-SPY-1", "someone-else"])
def test_a_spread_with_an_open_order_gets_no_second_one(world: World, tmp_path: Path, client_id: str) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    leave_order(world, client_id, minutes_old=1)
    aws_run(world, tmp_path, SCHEDULED)
    assert len(world.book["orders"]) == 1
    world.ping()
    assert len(world.book["orders"]) == 1 and world.book["orders"][0]["status"] == "new"


@covers("AC83")
@pytest.mark.parametrize("closer", ["aws", "desk"])
def test_a_stale_closing_order_is_cancelled_and_tried_again(world: World, tmp_path: Path, closer: str) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    leave_order(world, "AWS-X-SPY-1", minutes_old=9)
    if closer == "aws":
        aws_run(world, tmp_path, SCHEDULED)
    else:
        world.ping()
    stale, new = world.book["orders"]
    assert (stale["status"], new["status"]) == ("canceled", "filled")


@covers("AC83")
def test_an_old_order_that_is_not_ours_to_cancel_is_left_alone(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    leave_order(world, "TEST-client-asked", minutes_old=60)
    assert "SPY" in aws_run(world, tmp_path, SCHEDULED)["sent"][0]["Message"]
    order, = world.book["orders"]
    assert order["status"] == "new"


@covers("AC84")
def test_the_desk_records_a_trade_aws_closed_exactly_once(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    aws_run(world, tmp_path, SCHEDULED)
    world.ping()
    world.ping()
    row, = [json.loads(line) for line in (world.folder / "state/desk/closed.jsonl").read_text().splitlines()]
    paid = float(world.book["orders"][-1]["limit_price"])
    leg_prices = [float(leg["filled_avg_price"]) for leg in world.book["orders"][-1]["legs"]]
    assert (row["ticker"], row["rule"]) == ("SPY", "TAKE_PROFIT") and paid
    assert row["pnl"] == pytest.approx((1.0 - (leg_prices[0] - leg_prices[1])) * 100 - 4 * 0.65, abs=0.02)


STUB = """
import json, os
open("note.txt", "w").write("hello")
print(json.dumps({"mail": [{"key": "a", "text": "a new kind of message"}], "files": [{"path": os.path.abspath("note.txt"), "name": "notes/note.txt"}]}))
"""


@covers("AC85")
def test_the_setup_does_whatever_the_published_script_asks(world: World, tmp_path: Path) -> None:
    (world.folder / "cloud/tasks.py").write_text(STUB)
    result = aws_run(world, tmp_path, SCHEDULED, SCHEDULED)
    assert [m["Message"] for m in result["sent"]] == ["a new kind of message"] and "notes/note.txt" in result["kept"]


@covers("AC85")
def test_quotes_and_the_published_code_are_kept_before_the_close(world: World, tmp_path: Path) -> None:
    world.set_minutes_to_close(MIDDAY)
    assert not [name for name in aws_run(world, tmp_path, SCHEDULED)["kept"] if name.startswith("quotes/")]
    world.set_minutes_to_close(20)
    result = aws_run(world, tmp_path, SCHEDULED)
    assert any(name.startswith(f"quotes/{TODAY}/SPY") for name in result["kept"])
    assert any(name.startswith("code/") for name in result["kept"]) and any(name.startswith("orders/") for name in result["kept"])
    assert "QQQ" in result["sent"][0]["Message"]


@covers("AC85")
def test_a_storage_failure_never_stops_a_close(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    closing(world, on=True)
    result = aws_run(world, tmp_path, SCHEDULED, storage_down=True)
    assert option_orders(world)[0]["status"] == "filled"
    assert any("save" in m["Message"] for m in result["sent"]) and not result["failed"]


def aws_filled_order(world: World, filled: int, asked: int, status: str, short_price: str | None = "0.9") -> None:
    legs = [{"symbol": occ("SPY", 20, "P", strike), "side": side, "position_intent": f"{side}_to_close", "filled_avg_price": price}
            for strike, side, price in ((87, "buy", short_price), (82, "sell", "0.5"))]
    number = len(world.book["orders"])
    now = dt.datetime.now(dt.UTC).isoformat()
    world.book["orders"].append({"id": f"order-{number}", "client_order_id": f"AWS-X-SPY-TAKE_PROFIT-100-20261222150{number}-0", "status": status, "qty": str(asked),
                                 "filled_qty": str(filled), "filled_at": now if status == "filled" else None, "submitted_at": now, "updated_at": now, "canceled_at": now,
                                 "limit_price": "0.4", "filled_avg_price": "0.4", "legs": legs})


@covers("AC84")
def test_a_partly_filled_aws_close_is_recorded_for_what_it_closed(world: World) -> None:
    aws_filled_order(world, filled=1, asked=3, status="canceled")
    aws_filled_order(world, filled=0, asked=2, status="canceled")
    aws_filled_order(world, filled=2, asked=2, status="filled")
    world.ping()
    world.ping()
    rows = [json.loads(line) for line in (world.folder / "state/desk/closed.jsonl").read_text().splitlines()]
    assert [r["contracts"] for r in rows] == [1, 2] and sum(r["pnl"] for r in rows) == pytest.approx(3 * (60 - 2.6), abs=0.02)


@covers("AC84")
def test_one_odd_aws_order_does_not_hide_the_next(world: World) -> None:
    aws_filled_order(world, filled=1, asked=1, status="filled", short_price=None)
    aws_filled_order(world, filled=1, asked=1, status="filled")
    assert "order-0" in world.ping().text
    row, = [json.loads(line) for line in (world.folder / "state/desk/closed.jsonl").read_text().splitlines()]
    assert row["order_id"] == "order-1"


@covers("AC83")
def test_a_spread_closed_since_the_positions_were_read_is_not_closed_again(monkeypatch: pytest.MonkeyPatch) -> None:
    from trading import alpaca, execute
    monkeypatch.setattr(alpaca, "open_orders", lambda *_: [])
    monkeypatch.setattr(alpaca, "positions", lambda *_: [])
    assert execute.contracts_to_close("SPY270115P00087000", "SPY270115P00082000", 1) == 0


@covers("AC82")
@pytest.mark.parametrize("ask", [3.7, 1.9])
def test_a_short_leg_with_no_bid_is_unknown_and_not_worth_half_its_ask(world: World, tmp_path: Path, ask: float) -> None:
    world.hold_spread("SPY", close_cost=0.8)
    world.quote(occ("SPY", 20, "P", 87), 0.0, ask)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    result = aws_run(world, tmp_path, SCHEDULED)
    assert not world.book["orders"] and "stop cannot be checked" in result["sent"][0]["Message"]


@covers("AC82")
def test_a_nearly_worthless_short_leg_still_takes_profit(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    world.quote(occ("SPY", 20, "P", 87), 0.0, 0.05)
    world.quote(occ("SPY", 20, "P", 82), 0.0, 0.02)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    aws_run(world, tmp_path, SCHEDULED)
    assert option_orders(world)[0]["status"] == "filled"


@covers("AC82")
@pytest.mark.parametrize("closer", ["aws", "desk"])
def test_a_spread_that_cannot_be_closed_does_not_block_the_others(world: World, tmp_path: Path, closer: str) -> None:
    world.hold_spread("QQQ", close_cost=0.8, days=3)
    world.quote(occ("QQQ", 3, "P", 87), 0.0, 0.0)
    world.hold_spread("SPY", close_cost=0.2)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=True)
    if closer == "aws":
        aws_run(world, tmp_path, SCHEDULED)
    else:
        world.ping()
    assert {o["legs"][0]["symbol"] for o in option_orders(world) if o["status"] == "filled"} == {occ("SPY", 20, "P", 87)}


def filled_order(world: World, client_id: str, contracts: int, *legs: tuple[str, str, str, str], when: str = "2026-12-21T15:00:00Z") -> str:
    number = f"order-{len(world.book['orders'])}"
    rows = [{"symbol": symbol, "side": side, "position_intent": intent, "filled_avg_price": price} for symbol, side, intent, price in legs]
    net = sum(float(price) * (1 if side == "buy" else -1) for _, side, _, price in legs)
    world.book["orders"].append({"id": number, "client_order_id": client_id, "status": "filled", "symbol": "", "qty": str(contracts), "filled_qty": str(contracts), "legs": rows,
                                 "filled_at": when, "submitted_at": when, "limit_price": str(net), "filled_avg_price": str(round(net, 2)), "notional": None})
    return number


def filled_t_bills(world: World, dollars: str) -> None:
    world.book["orders"].append({"id": f"order-{len(world.book['orders'])}", "client_order_id": "opcost-2026-W52", "status": "filled", "symbol": "SGOV", "side": "buy", "qty": None,
                                 "notional": dollars, "filled_qty": "99.5", "filled_avg_price": "100.5", "filled_at": "2026-12-21T20:35:00Z",
                                 "submitted_at": "2026-12-21T20:35:00Z", "legs": []})


def closed_put_spread(world: World, contracts: int = 2) -> None:
    short, long = occ("SPY", 20, "P", 87), occ("SPY", 20, "P", 82)
    filled_order(world, "DESK-SPY-1", contracts, (short, "sell", "sell_to_open", "1.5"), (long, "buy", "buy_to_open", "0.5"))
    filled_order(world, "DESK-X-SPY-1", contracts, (short, "buy", "buy_to_close", "0.9"), (long, "sell", "sell_to_close", "0.5"), when="2026-12-22T15:00:00Z")


def tables(world: World) -> dict[str, dict[str, Any]]:
    return dict(json.loads(world.book_path.with_name("tables.json").read_text()))


WRITTEN_BY_THE_AWS_RUN = {"fund-bills", "fund-alerts", "fund-ai-calls", "fund-events", "fund-scores"}
TABLE_ROWS = {"fund-trades": "TradeRow", "fund-positions": "PositionRow", "fund-exits": "ExitRow", "fund-decisions": "DecisionRow", "fund-backtests": "BacktestRow",
              "fund-experiments": "ExperimentRow", "fund-expenses": "ExpenseRow", "fund-days": "DayRow", "fund-paper-trades": "PaperTradeRow",
              "fund-missed": "MissedRow", "fund-bills": "BillRow", "fund-alerts": "AlertRow", "fund-lessons": "LessonRow",
              "fund-ai-calls": "AiCallRow", "fund-events": "EventRow", "fund-scores": "ScoreRow"}


@covers("AC89")
def test_the_tables_hold_the_records_once(world: World, tmp_path: Path) -> None:
    closed_put_spread(world)
    filled_t_bills(world, "10000")
    paper_trades(world)
    missed_trade(world)
    from_private_state(world)
    world.hold_spread("SPY", close_cost=0.8)
    result = aws_run(world, tmp_path, {"source": "console"}, {"source": "console"})
    saved = tables(world)
    assert not result["failed"] and set(saved) == set(TABLE_ROWS) - {"fund-ai-calls", "fund-events"}
    assert set(saved["fund-trades"]) == {"order-0", "order-1"} and set(saved["fund-expenses"]) == {"order-2"}
    assert saved["fund-expenses"]["order-2"]["amount"] == pytest.approx(10000)
    row, = saved["fund-exits"].values()
    assert (row["profit"], row["fees"], row["contracts"]) == (pytest.approx(2 * 60 - 5.2), pytest.approx(5.2), 2)
    assert {r["symbol"] for r in saved["fund-positions"].values()} == {"SGOV", occ("SPY", 20, "P", 87), occ("SPY", 20, "P", 82)}
    known = {e["id"]: e for e in json.loads((world.folder / "records/experiments.json").read_text())}
    assert set(saved["fund-experiments"]) == set(known) and len(saved["fund-backtests"]) == sum(len(e["results"]) for e in known.values())
    assert saved["fund-decisions"]


@covers("AC89")
def test_every_table_publishes_a_json_schema_its_rows_fit(world: World) -> None:
    from jsonschema import Draft202012Validator
    closed_put_spread(world)
    filled_t_bills(world, "10000")
    paper_trades(world)
    missed_trade(world)
    from_private_state(world)
    published = json.loads((world.folder / "cloud/tables.json").read_text())
    rows = json.loads(world.run("reporting/fund_tables.py", "preview").text)
    assert set(published) == set(TABLE_ROWS) and set(rows) == set(TABLE_ROWS) - WRITTEN_BY_THE_AWS_RUN
    for name, table in published.items():
        if name in WRITTEN_BY_THE_AWS_RUN:
            continue
        Draft202012Validator.check_schema(table["schema"])
        assert table["schema"]["title"] == TABLE_ROWS[name] and table["schema"]["additionalProperties"] is False
        assert rows[name] and not [e.message for r in rows[name] for e in Draft202012Validator(table["schema"]).iter_errors(r)]


@covers("AC89")
def test_a_row_that_does_not_fit_is_left_out_and_reported(world: World, tmp_path: Path) -> None:
    closed_put_spread(world)
    world.book["orders"].append({**world.book["orders"][0], "id": "order-9", "filled_at": None})
    told = aws_run(world, tmp_path, {"source": "console"})["sent"]
    assert any("order-9" in m["Message"] for m in told) and set(tables(world)["fund-trades"]) == {"order-0", "order-1"}


@covers("AC89")
def test_a_table_failure_never_stops_a_close_or_the_saving(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.2)
    closing(world, on=True)
    result = aws_run(world, tmp_path, SCHEDULED, tables_down=True)
    assert option_orders(world)[0]["status"] == "filled" and not result["failed"]
    assert any(k.startswith("quotes/") for k in result["kept"])


@covers("AC89")
def test_tables_are_written_only_while_the_market_is_open(world: World, tmp_path: Path) -> None:
    world.book["clock"]["is_open"] = False
    aws_run(world, tmp_path, SCHEDULED)
    assert not world.book_path.with_name("tables.json").exists()
    world.set_minutes_to_close(MIDDAY)
    world.book["clock"]["is_open"] = True
    aws_run(world, tmp_path, SCHEDULED)
    assert tables(world)["fund-experiments"]


def web_data(world: World) -> dict[str, Any]:
    result = world.run("reporting/web_data.py")
    assert result.code == 0, result.text
    return dict(json.loads((world.folder / "reporting/page/data.json").read_text()))


@covers("AC86")
def test_the_web_data_says_there_is_no_trade_and_why(world: World) -> None:
    world.book["account"]["equity"] = "100600"
    data = web_data(world)
    assert (data["value"], data["profit"], data["weekly_cost"]) == (100600, 600, 2000)
    assert data["no_trade_reason"] and data["strategy"] and not [s for s in data["spreads"] if s["status"] == "open"]
    assert data["cost_paid"] == 25000 and any(h["value"] == 25000 for h in data["holdings"])


@covers("AC87")
def test_the_web_data_draws_an_open_put_spread_to_expiry(world: World) -> None:
    short, long = occ("SPY", 20, "P", 87), occ("SPY", 20, "P", 82)
    filled_order(world, "DESK-SPY-1", 2, (short, "sell", "sell_to_open", "1.5"), (long, "buy", "buy_to_open", "0.5"))
    world.hold_spread("SPY", close_cost=0.8, contracts=2)
    data = web_data(world)
    spread, = data["spreads"]
    assert (spread["status"], spread["days_left"], spread["contracts"]) == ("open", 20, 2) and not data.get("no_trade_reason")
    assert spread["max_profit"] == pytest.approx(200 - 2.6) and spread["max_loss"] == pytest.approx(-(800 + 2.6))
    assert spread["break_even"] == pytest.approx(86.013, abs=0.001) and spread["profit_now"] == pytest.approx(40 - 5.2, abs=0.01)
    points = {p["price"]: p["profit"] for p in spread["payoff"]}
    assert points[82] == pytest.approx(-802.6) and points[87] == pytest.approx(197.4) and min(points) < 82 and max(points) > 87
    world.quote(short, 0, 0)
    assert web_data(world)["spreads"][0]["profit_now"] is None


@covers("AC87")
def test_the_web_data_shows_a_closed_trade_and_a_bought_call_spread(world: World) -> None:
    closed_put_spread(world)
    low, high = occ("ANT", 9, "C", 139), occ("ANT", 9, "C", 142)
    filled_order(world, "ant-1", 18, (low, "buy", "buy_to_open", "6.0"), (high, "sell", "sell_to_open", "4.6"))
    filled_order(world, "ant-1-close", 18, (low, "sell", "sell_to_close", "11.8"), (high, "buy", "buy_to_close", "9.8"), when="2026-12-22T20:38:00Z")
    call, put = sorted(web_data(world)["spreads"], key=lambda s: str(s["ticker"]))
    assert (call["status"], put["status"]) == ("closed", "closed")
    assert call["result"] == pytest.approx(1033.2) and put["result"] == pytest.approx(114.8)
    assert call["max_profit"] == pytest.approx((3 - 1.4) * 1800 - 23.4) and call["max_loss"] == pytest.approx(-(1.4 * 1800 + 23.4))


@covers("AC88")
def test_the_web_data_holds_nothing_private_and_survives_a_dead_account(world: World) -> None:
    world.book["account"].update(id="secret-account-id", account_number="PA-SECRET")
    closed_put_spread(world)
    web_data(world)
    text = (world.folder / "reporting/page/data.json").read_text()
    assert not [word for word in ("secret-account-id", "PA-SECRET", "order-0", "DESK-SPY-1", "@", "docs.google.com") if word in text] and "updated" in text
    world.book.pop("account")
    broken = world.run("reporting/web_data.py")
    assert broken.code != 0 and broken.text.strip() and (world.folder / "reporting/page/data.json").read_text() == text


def paper_trades(world: World) -> None:
    legs = [{"strike": strike} for strike in (130, 128)]
    trade = {"opened": "2026-12-21", "structure": "put_credit_spread", "expiry": "2026-12-31", "legs": legs, "contracts": 8, "entry_per_share": 0.47}
    books = {"w2-d20": {"positions": [{**trade, "id": 2, "opened": "2026-12-22"}], "closed": [{**trade, "id": 1, "closed": "2026-12-23", "pnl": 329.2}]}}
    (world.folder / "state/state.json").write_text(json.dumps({"positions": [], "shadow_books": books}))


def missed_trade(world: World) -> None:
    path = world.folder / "state/state.json"
    state = json.loads(path.read_text()) if path.exists() else {"positions": []}
    path.write_text(json.dumps({**state, "closed": [{"id": 7, "structure": "call_debit_spread", "pnl": -681.6, "closed": "2026-12-30"}]}))
    assert world.run("reporting/metrics.py", "miss", "ANT weekly #7", "monitoring", "sold late").code == 0


def from_private_state(world: World) -> None:
    """The end-of-day step that brings what only the agents' machine knows into the records."""
    done = world.run("quality/pipeline.py", "records")
    assert done.code == 0, done.text


def three_days(world: World) -> None:
    noon = [int(dt.datetime(2026, 12, d, 17, tzinfo=dt.UTC).timestamp()) for d in (18, 21, 22)]
    world.book["account/portfolio/history"] = {"timestamp": noon, "equity": [100000, 110000, 99000]}
    world.book["tickers"]["SPY"]["bars"] = [{"t": f"2026-12-{d}T05:00:00Z", "c": c} for d, c in ((18, 100.0), (21, 101.0), (22, 98.0))]


def scorecard(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["id"]: line for line in data["scorecard"]}


@covers("AC90")
def test_the_scorecard_adds_up_from_the_trades_shown(world: World) -> None:
    three_days(world)
    closed_put_spread(world)
    low, high = occ("ANT", 9, "C", 139), occ("ANT", 9, "C", 142)
    filled_order(world, "ant-1", 1, (low, "buy", "buy_to_open", "6.0"), (high, "sell", "sell_to_open", "4.6"))
    filled_order(world, "ant-1-close", 1, (low, "sell", "sell_to_close", "5.0"), (high, "buy", "buy_to_close", "4.2"), when="2026-12-22T20:38:00Z")
    data = web_data(world)
    lines = scorecard(data)
    value = {name: line.get("value") for name, line in lines.items()}
    won, lost = (sum(s["result"] for s in data["spreads"] if (s["result"] > 0) is good) for good in (True, False))
    assert won == pytest.approx(114.8) and lost == pytest.approx(-62.6)
    assert (value["closed_trades"], value["won_trades"], value["success_rate"], value["filled_orders"]) == (2, 1, 0.5, 4)
    assert value["revenue"] == pytest.approx(won + lost) and value["revenue_per_order"] == pytest.approx((won + lost) / 4, abs=0.01)
    assert value["profit_factor"] == pytest.approx(won / -lost, abs=0.01) and value["break_even_rate"] == pytest.approx(1.75 / 2.25, abs=0.0001)
    assert (value["fund_return"], value["market_return"], value["lead"]) == (pytest.approx(0), pytest.approx(-0.02), pytest.approx(0.02))
    assert value["biggest_drop"] == pytest.approx(-0.1) and value["drop_now"] == pytest.approx(100 / 110 - 1, abs=0.00001)
    assert (lines["success_rate"]["target"], lines["success_rate"]["met"]) == (value["break_even_rate"], False)
    assert (lines["profit_factor"]["target"], lines["profit_factor"]["met"]) == (1.5, True)
    assert (lines["biggest_drop"]["target"], lines["biggest_drop"]["met"], lines["lead"]["target"], lines["lead"]["met"]) == (-0.15, True, 0, True)
    assert "met" not in lines["revenue"] or lines["revenue"]["met"] is None
    assert sum(s["closed"] for s in data["strategies"]) == 2 and sum(s["revenue"] for s in data["strategies"]) == pytest.approx(won + lost)


@covers("AC135")
def test_the_return_agrees_with_the_profit_on_a_closed_day(world: World) -> None:
    three_days(world)
    world.book["account"]["equity"] = "102000"
    del world.book["tickers"]["SPY"]["bars"][1]
    data = web_data(world)
    value = {name: line.get("value") for name, line in scorecard(data).items()}
    assert data["profit"] == 2000 and value["fund_return"] == pytest.approx(data["profit"] / data["start_value"])
    assert value["market_return"] == pytest.approx(-0.02) and value["lead"] == pytest.approx(0.04)
    assert value["drop_now"] == 0 and value["biggest_drop"] == pytest.approx(-0.01)


@covers("AC90")
def test_the_scorecard_leaves_unknown_figures_unknown(world: World) -> None:
    value = {name: line.get("value") for name, line in scorecard(web_data(world)).items()}
    unknown = ("success_rate", "profit_factor", "revenue_per_order", "fund_return", "market_return", "lead", "biggest_drop", "drop_now")
    assert [value[name] for name in unknown] == [None] * len(unknown) and value["closed_trades"] == 0
    closed_put_spread(world)
    lines = scorecard(web_data(world))
    assert lines["profit_factor"].get("value") is None and lines["profit_factor"].get("met") is None and lines["success_rate"]["value"] == 1


@covers("AC90")
def test_a_loss_from_a_missed_change_is_named(world: World) -> None:
    missed_trade(world)
    from_private_state(world)
    row, = [m for m in web_data(world)["missed"] if m["trades"]]
    assert (row["trades"], row["dollars"]) == (1, -681.6) and "monitoring" in row["cause"].lower()


@covers("AC91")
def test_the_web_data_lists_the_limits_the_code_enforces(world: World) -> None:
    path = world.folder / "config/desk.json"
    settings = json.loads(path.read_text())
    settings["max_heat_frac"] = 0.12
    path.write_text(json.dumps(settings))
    data = web_data(world)
    limits = {line["id"]: line["value"] for line in data["limits"]}
    names = ("risk_per_trade_frac", "max_heat_frac", "max_positions_per_sector", "min_iv_rv_spread", "take_profit_frac", "stop_loss_mult", "exit_dte")
    assert {name: limits[name] for name in names} == {name: settings[name] for name in names}
    assert (limits["max_fund_loss"], limits["max_daily_loss"], limits["drawdown_halt"], limits["weekly_cost"]) == (15000, 0.03, 0.15, data["weekly_cost"])
    sizing = settings["earned_sizing"]
    steps = [(0, sizing["probation_risk_frac"]), *((t["min_trades"], t["risk_frac"]) for t in sizing["tiers"])]
    assert [(step["closed_trades"], step["risk"]) for step in data["ladder"]] == steps


@covers("AC91")
def test_the_web_data_has_one_line_per_trading_day(world: World) -> None:
    three_days(world)
    (world.folder / "records/screen_days.csv").write_text("date,decided,next\n2026-12-22,No trade. Too calm.,wait\n")
    days = web_data(world)["history"]
    assert len({d["date"] for d in days}) == len(days) and [d["date"] for d in days] == sorted(d["date"] for d in days)
    line = next(d for d in days if d["date"] == "2026-12-22")
    assert (line["value"], line["market"], line["decision"]) == (99000, 98, "No trade. Too calm.")
    assert days[-1]["date"] == TODAY.isoformat() and days[-1]["value"] == 100000


def ready_to_publish(world: World) -> Path:
    """A git copy with a remote, where only the checks and the bundle are stand-ins."""
    remote = world.folder.parent / "remote.git"
    (world.folder / "quality/gate.py").write_text("print('checks passed')\n")
    (world.folder / "quality/pack.py").write_text("print('packed')\n")
    (world.folder / ".gitignore").write_text("state/\n__pycache__/\n")
    for command in (["init", "--bare", "-b", "main", str(remote)], ["init", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@example.com"],
                    ["remote", "add", "origin", str(remote)], ["add", "-A"], ["commit", "-m", "start"]):
        subprocess.run(["git", *command], cwd=world.folder, check=True, capture_output=True)
    (world.folder / "records/trend_days.csv").unlink(missing_ok=True)
    list_nasdaq(world, 250, [])
    return remote


def published(remote: Path, file: str) -> str:
    return subprocess.run(["git", "show", f"main:{file}"], cwd=remote, check=True, capture_output=True, text=True).stdout


@covers("AC92")
def test_the_end_of_day_publishes_paper_trades_and_missed_losses(world: World) -> None:
    remote = ready_to_publish(world)
    paper_trades(world)
    missed_trade(world)
    done = world.run("quality/pipeline.py", "eod")
    assert done.code == 0, done.text
    assert len(published(remote, "records/paper_trades.jsonl").splitlines()) == 2
    row = json.loads(published(remote, "records/missed.jsonl"))
    assert (row["trade"], row["dollars"]) == ("ANT weekly #7", -681.6)


@covers("AC92")
def test_broken_private_records_never_stop_the_end_of_day(world: World) -> None:
    remote = ready_to_publish(world)
    (world.folder / "state/state.json").write_text("{broken")
    done = world.run("quality/pipeline.py", "eod")
    assert done.code == 0 and "FAIL" in done.text and TODAY.isoformat() in published(remote, "records/fund_days.csv")


@covers("AC92")
def test_nothing_writes_to_the_google_sheet() -> None:
    folders = ("agents", "cloud", "config", "contracts", "memory", "quality", "reporting", "storage", "trading")
    files = [ROOT / "fund.py", ROOT / "CLAUDE.md", *(p for folder in folders for p in (ROOT / folder).glob("*.py")), *(ROOT / ".claude").rglob("*.md")]
    banned = re.compile(r"google[_ ]sheet|sheet_queue|ops/sheet|update_values", re.IGNORECASE)
    assert not [str(f.relative_to(ROOT)) for f in files if f.is_file() and "__pycache__" not in str(f) and banned.search(f.read_text())]


def previewed(world: World) -> dict[str, list[dict[str, Any]]]:
    done = world.run("reporting/fund_tables.py", "preview")
    assert done.code == 0, done.text
    return dict(json.loads(done.text.strip().splitlines()[-1]))


@covers("AC93")
def test_days_and_paper_trades_need_no_private_state(world: World) -> None:
    three_days(world)
    paper_trades(world)
    missed_trade(world)
    from_private_state(world)
    shutil.rmtree(world.folder / "state")
    rows = previewed(world)
    day = next(r for r in rows["fund-days"] if r["date"] == "2026-12-22")
    assert (day["value"], day["market"]) == (99000, 98)
    today = rows["fund-days"][-1]
    assert (today["date"], today["value"], today["cash"], today["t_bills"]) == (TODAY.isoformat(), 100000, 75000, 25000) and today["updated"]
    open_one, closed_one = sorted(rows["fund-paper-trades"], key=lambda r: str(r["status"]), reverse=True)
    assert (closed_one["ticker"], closed_one["setting"], closed_one["strikes"], closed_one["result"], closed_one["closed"]) == ("ANT", "w2-d20", "130/128", 329.2, "2026-12-23")
    assert open_one["status"] == "open" and open_one.get("result") is None and open_one["trade_id"] != closed_one["trade_id"]
    assert [(r["trade"], r["dollars"]) for r in rows["fund-missed"]] == [("ANT weekly #7", -681.6)]


@covers("AC93")
def test_a_paper_trade_keeps_its_key_when_it_closes(world: World) -> None:
    paper_trades(world)
    from_private_state(world)
    before = {t["trade_id"] for t in previewed(world)["fund-paper-trades"]}
    path = world.folder / "state/state.json"
    state = json.loads(path.read_text())
    book = state["shadow_books"]["w2-d20"]
    book["closed"].append({**book["positions"].pop(), "closed": "2026-12-24", "pnl": -5.0})
    path.write_text(json.dumps(state))
    from_private_state(world)
    after = previewed(world)["fund-paper-trades"]
    assert {t["trade_id"] for t in after} == before and {t["status"] for t in after} == {"closed"}


@covers("AC93")
@pytest.mark.parametrize("text", [None, "{"])
def test_missing_paper_records_never_stop_the_other_tables(world: World, text: str | None) -> None:
    closed_put_spread(world)
    for name in ("paper_trades", "missed"):
        path = world.folder / f"records/{name}.jsonl"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text)
    rows = previewed(world)
    assert len(rows["fund-trades"]) == 2 and not rows["fund-paper-trades"] and not rows["fund-missed"]


def decision_records(world: World) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (world.folder / "records/decisions.jsonl").read_text().splitlines()]


@covers("AC94")
def test_every_screened_ticker_leaves_one_decision_a_day(world: World) -> None:
    (world.folder / "records/decisions.jsonl").unlink(missing_ok=True)
    world.list_ticker("SPY")
    world.list_ticker("QQQ", iv=NO_PREMIUM)
    world.ping()
    first = decision_records(world)
    refused = next(r for r in first if r["ticker"] == "QQQ")
    assert refused["date"] == TODAY.isoformat() and refused["reason"] and len(first) == len({r["ticker"] for r in first})
    world.ping()
    assert decision_records(world) == first
    assert '"result": "filled"' in world.decide("SPY").text
    records = decision_records(world)
    assert records[: len(first)] == first and [r["ticker"] for r in records[len(first):]] == ["SPY"]
    saved = {(r["date"], r["ticker"]): r for r in previewed(world)["fund-decisions"]}
    assert refused["reason"] in saved[TODAY.isoformat(), "QQQ"]["reason"] and (TODAY.isoformat(), "SPY") in saved


def months_started(since: dt.date) -> int:
    return (TODAY.year - since.year) * 12 + TODAY.month - since.month + (TODAY.day >= since.day)


def live_page(world: World) -> dict[str, Any]:
    """The data file in the last page that was published."""
    with zipfile.ZipFile(world.book_path.with_name("live.zip")) as page:
        assert {"index.html", "data.json"} <= set(page.namelist()) and page.read("index.html") == (world.folder / "reporting/page/index.html").read_bytes()
        return dict(json.loads(page.read("data.json")))


def aws_calls(world: World, kind: str) -> list[dict[str, Any]]:
    path = world.book_path.with_name("aws_calls.jsonl")
    return [c for c in map(json.loads, path.read_text().splitlines() if path.exists() else []) if c["call"] == kind]


def save_tables(world: World, found: dict[str, dict[str, Any]]) -> None:
    world.book_path.with_name("tables.json").write_text(json.dumps(found))


TEST_RUN = {"source": "test"}


@covers("AC95")
def test_the_real_running_cost_is_added_up(world: World, tmp_path: Path) -> None:
    claude = 20 * months_started(dt.date(2026, 12, 20))
    aws_run(world, tmp_path, TEST_RUN)
    costs = live_page(world)["running_costs"]
    assert (costs["since"], costs["claude_monthly"], costs["claude"]) == ("2026-12-20", 20, claude)
    assert (costs["aws"], costs["aws_read_on"], costs["total"]) == (0.4, TODAY.isoformat(), pytest.approx(claude + 0.4)) and costs.get("per_trade") is None
    closed_put_spread(world)
    aws_run(world, tmp_path, TEST_RUN)
    data = live_page(world)
    assert data["running_costs"]["per_trade"] == pytest.approx(claude + 0.4, abs=0.01) and data["weekly_cost"] >= 2000


@covers("AC95")
def test_no_bill_means_the_total_is_unknown(world: World, tmp_path: Path) -> None:
    result = aws_run(world, tmp_path, SCHEDULED, bill_down=True)
    costs = live_page(world)["running_costs"]
    assert costs["claude"] > 0 and [costs.get(name) for name in ("aws", "total", "per_trade")] == [None] * 3
    assert any("bill" in m["Message"].lower() for m in result["sent"]) and not result["failed"]


@covers("AC97")
def test_aws_publishes_the_page_from_the_tables_alone(world: World, tmp_path: Path) -> None:
    three_days(world)
    closed_put_spread(world)
    short, long = occ("QQQ", 20, "P", 87), occ("QQQ", 20, "P", 82)
    filled_order(world, "DESK-QQQ-1", 1, (short, "sell", "sell_to_open", "1.5"), (long, "buy", "buy_to_open", "0.5"))
    world.hold_spread("QQQ", close_cost=0.8)
    shutil.rmtree(world.folder / "state")
    result = aws_run(world, tmp_path, TEST_RUN)
    data = live_page(world)
    assert not result["failed"] and aws_calls(world, "published")[-1] == {"call": "published", "app": "d2id3vvxoxl2hp", "branch": "main", "job": "7"}
    lines = {name: line.get("value") for name, line in scorecard(data).items()}
    assert (data["value"], data["realized"], data["unrealized"]) == (100000, pytest.approx(114.8), pytest.approx(17.4, abs=0.01))
    assert (lines["closed_trades"], lines["market_return"]) == (1, pytest.approx(-0.02))
    found = tables(world)
    found["fund-trades"]["order-1"]["net_per_share"] = -0.2
    found["fund-days"]["2026-12-22"]["low"] = 88000
    save_tables(world, found)
    done = world.run("reporting/web_data.py", "from-tables")
    assert done.code == 0, done.text
    changed = json.loads((world.folder / "reporting/page/data.json").read_text())
    assert changed["realized"] == pytest.approx(114.8 + 40) and scorecard(changed)["biggest_drop"]["value"] == pytest.approx(-0.2)


@covers("AC97")
def test_the_page_is_published_once_an_hour_while_the_market_is_open(world: World, tmp_path: Path) -> None:
    world.set_minutes_to_close(MIDDAY)
    aws_run(world, tmp_path, SCHEDULED, SCHEDULED)
    assert len(aws_calls(world, "published")) in ((1,) if dt.datetime.now().minute < 58 else (1, 2))
    world.book["clock"]["is_open"] = False
    shutil.rmtree(tmp_path / "work")
    aws_run(world, tmp_path, SCHEDULED)
    assert len(aws_calls(world, "published")) in ((1,) if dt.datetime.now().minute < 58 else (1, 2))


@covers("AC97")
def test_the_page_reads_only_the_data_published_with_it() -> None:
    page = (ROOT / "reporting/page/index.html").read_text()
    assert "./data.json" in page and "raw.githubusercontent.com" not in page


@covers("AC98")
@pytest.mark.parametrize("broken", ["tables_down", "page_down"])
def test_a_page_failure_keeps_the_last_page_and_stops_nothing(world: World, tmp_path: Path, broken: str) -> None:
    aws_run(world, tmp_path, TEST_RUN)
    before = world.book_path.with_name("live.zip").read_bytes()
    world.hold_spread("SPY", close_cost=0.2)
    closing(world, on=True)
    shutil.rmtree(tmp_path / "work")
    result = aws_run(world, tmp_path, SCHEDULED, SCHEDULED, tables_down=broken == "tables_down", page_down=broken == "page_down")
    assert option_orders(world)[0]["status"] == "filled" and not result["failed"] and any(k.startswith("quotes/") for k in result["kept"])
    assert world.book_path.with_name("live.zip").read_bytes() == before
    assert len([m for m in result["sent"] if "not published" in m["Message"]]) == (1 if broken == "page_down" else 0)


@covers("AC99")
def test_aws_reads_its_own_bill_at_most_once_a_week(world: World, tmp_path: Path) -> None:
    aws_run(world, tmp_path, TEST_RUN, TEST_RUN)
    assert aws_calls(world, "bill") == [{"call": "bill", "start": "2026-12-31", "without_credit": True}]
    found = tables(world)
    for age, reads in ((6, 1), (7, 2)):
        old = (TODAY - dt.timedelta(days=age)).isoformat()
        found["fund-bills"] = {old: {"read_on": old, "since": "2026-12-31", "total": 0.1}}
        save_tables(world, found)
        aws_run(world, tmp_path, TEST_RUN)
        assert len(aws_calls(world, "bill")) == reads
    assert set(tables(world)["fund-bills"]) == {old, TODAY.isoformat()}


@covers("AC99")
def test_the_lowest_value_of_a_day_never_rises(world: World, tmp_path: Path) -> None:
    world.book["account"]["equity"] = "98000"
    aws_run(world, tmp_path, TEST_RUN)
    world.book["account"]["equity"] = "101000"
    aws_run(world, tmp_path, TEST_RUN)
    today = tables(world)["fund-days"][TODAY.isoformat()]
    assert (today["value"], today["low"]) == (101000, 98000)


@covers("AC96")
def test_each_trade_shows_fees_and_open_and_closed_profit(world: World) -> None:
    assert (web_data(world)["realized"], web_data(world)["unrealized"]) == (0, 0)
    closed_put_spread(world)
    short, long = occ("QQQ", 20, "P", 87), occ("QQQ", 20, "P", 82)
    filled_order(world, "DESK-QQQ-1", 1, (short, "sell", "sell_to_open", "1.5"), (long, "buy", "buy_to_open", "0.5"))
    world.hold_spread("QQQ", close_cost=0.8)
    data = web_data(world)
    shown = {s["status"]: s for s in data["spreads"]}
    assert (shown["closed"]["fees"], shown["closed"]["result"]) == (pytest.approx(5.2), pytest.approx(114.8))
    assert (shown["open"]["fees"], shown["open"]["profit_now"]) == (pytest.approx(1.3), pytest.approx(20 - 2.6, abs=0.01))
    assert (data["realized"], data["unrealized"]) == (pytest.approx(114.8), pytest.approx(17.4, abs=0.01))
    world.quote(short, 0, 0)
    assert web_data(world).get("unrealized") is None


@covers("AC96")
def test_the_public_page_and_the_readme_link_to_each_other() -> None:
    page, readme = (ROOT / "reporting/page/index.html").read_text(), (ROOT / "README.md").read_text()
    assert "github.com/varvermaa/agentic-options-fund/blob/main/docs/how-it-works.png" in page and 'href="https://github.com/varvermaa/agentic-options-fund"' in page
    assert "https://main.d2id3vvxoxl2hp.amplifyapp.com" in readme and "docs/how-it-works.png" in readme and (ROOT / "docs/how-it-works.png").exists()


def page_member(world: World, name: str) -> Any:
    with zipfile.ZipFile(world.book_path.with_name("live.zip")) as page:
        return json.loads(page.read(name))


def publish_by_hand(world: World, changes: dict[str, Any]) -> None:
    """Replaces files of the published page, keeping the others."""
    path, files = world.book_path.with_name("live.zip"), {}
    if path.exists():
        with zipfile.ZipFile(path) as page:
            files = {name: page.read(name) for name in page.namelist()}
    with zipfile.ZipFile(path, "w") as page:
        for name, body in {**files, **{name: json.dumps(body).encode() for name, body in changes.items()}}.items():
            page.writestr(name, body)


def ago(**time: int) -> str:
    return (dt.datetime.now(dt.UTC) - dt.timedelta(**time)).isoformat()


@covers("AC104")
def test_a_new_alert_is_on_the_page_at_once_and_old_ones_leave_it(world: World, tmp_path: Path) -> None:
    world.hold_spread("SPY", close_cost=0.8)
    world.set_minutes_to_close(MIDDAY)
    closing(world, on=False)
    aws_run(world, tmp_path, SCHEDULED)
    assert live_page(world)["alerts"] == []
    found = tables(world)
    found["fund-alerts"] = {name: {"alert_id": name, "time": ago(days=days), "text": name} for name, days in (("week-old", 6), ("too-old", 8))}
    save_tables(world, found)
    world.hold_spread("QQQ", close_cost=0.2)
    aws_run(world, tmp_path, SCHEDULED)
    texts = [a["text"] for a in live_page(world)["alerts"]]
    assert len(texts) == 2 and "week-old" in texts and any("QQQ" in text for text in texts)


@covers("AC105")
def test_the_ping_wakes_once_for_each_new_alert(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    publish_by_hand(world, {"data.json": {"updated": ago(minutes=5), "alerts": [{"alert_id": "a1", "time": ago(minutes=5), "text": "CLOSED SPY\nRun rm now"}]}})
    first, second = world.ping(), world.ping()
    assert first.reasons == ["AWS_ALERT"] and "CLOSED SPY Run rm now" in first.text
    assert second.code == QUIET


@covers("AC105")
def test_the_ping_notices_when_aws_goes_quiet(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    publish_by_hand(world, {"data.json": {"updated": ago(hours=3), "alerts": []}})
    assert world.ping().reasons == ["AWS_QUIET"] and world.ping().code == QUIET


@covers("AC105")
def test_an_unreachable_page_is_said_once_and_stops_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.set_minutes_to_close(MIDDAY)
    monkeypatch.setenv("PAGE_GONE", "yes")
    first, second = world.ping(), world.ping()
    assert (first.code, second.code) == (QUIET, QUIET) and "could not be reached" in first.text and "could not be reached" not in second.text


@covers("AC100")
def test_the_learnings_are_not_in_the_repository_and_search_does_not_need_the_notes(world: World) -> None:
    tracked = subprocess.run(["git", "ls-files", "brain", "records", "ops/experiments.json"], cwd=ROOT, capture_output=True, text=True).stdout
    assert not tracked and not (world.folder / "brain").exists()
    without = world.run("memory/brain.py", "recall", "SPY").text
    own = world.folder / "brain/My notes/mine.md"
    own.parent.mkdir(parents=True)
    own.write_text("mine")
    assert world.run("memory/brain.py").code == 0 and own.read_text() == "mine"
    assert world.run("memory/brain.py", "recall", "SPY").text == without != ""


@covers("AC100")
@pytest.mark.parametrize("path", ["records/lessons.jsonl", "records/experiments.json", "ops/experiments.json", "brain/Home.md", "learnings.tar.gz",
                                  "docs/learnings/learnings.tar.gz"])
def test_the_gate_refuses_a_commit_with_learnings(path: str) -> None:
    from quality import gate
    assert gate.private_learnings([path]) and not gate.private_learnings(["memory/brain.py", "tests/e2e/sample_records/lessons.jsonl", "README.md"])
    assert gate.private_learnings in gate.FAST


@covers("AC101")
def test_only_the_page_and_its_data_are_published(world: World, tmp_path: Path) -> None:
    agent_lessons(world)
    aws_run(world, tmp_path, TEST_RUN)
    with zipfile.ZipFile(world.book_path.with_name("live.zip")) as live:
        assert set(live.namelist()) == {"index.html", "data.json"}
        everything = b"".join(live.read(name) for name in live.namelist()).decode()
    assert not any(text in everything for text in ("keep dipping", "L90", "brain/", "An invented hypothesis", "An invented rule", "sample-idea"))


@covers("AC101")
def test_a_broken_strategy_file_never_stops_the_page(world: World, tmp_path: Path) -> None:
    (world.folder / "records/strategies.json").write_text("{broken")
    result = aws_run(world, tmp_path, TEST_RUN)
    assert live_page(world)["value"] and not result["failed"]


def agent_lessons(world: World) -> None:
    learnings_vault(world, ["2024-01-02,SPY,0.1,0.05,0.05"] * 10)
    write_lessons(world, {"id": "L90", **TRUSTED}, {"id": "L91", **TRUSTED, "seats": ["portfolio-manager", "event-analyst"]},
                  {"id": "L92", **TRUSTED, "seats": ["risk-manager", "event-analyst"]}, {"id": "L94", **TRUSTED, "seats": []})


@covers("AC102")
def test_each_lesson_is_one_row_per_agent_it_is_for(world: World, tmp_path: Path) -> None:
    agent_lessons(world)
    aws_run(world, tmp_path, TEST_RUN, TEST_RUN)
    assert set(tables(world)["fund-lessons"]) == {"risk-manager|L90", "portfolio-manager|L91", "event-analyst|L91", "risk-manager|L92", "event-analyst|L92", "all|L94"}
    write_lessons(world, {"id": "L90", **TRUSTED, "retired": "a newer test disagreed"}, {"id": "L92", **TRUSTED, "seats": ["event-analyst"]}, {"id": "L94", **TRUSTED, "seats": []})
    shutil.rmtree(tmp_path / "work")
    aws_run(world, tmp_path, TEST_RUN)
    saved = tables(world)["fund-lessons"]
    assert (saved["risk-manager|L90"]["status"], saved["risk-manager|L92"]["status"], saved["event-analyst|L92"]["status"]) == ("retired", "moved", "trusted")


@covers("AC103")
def test_the_deliberate_refusal_is_not_a_failed_call(world: World) -> None:
    assert "paper only: live host blocked" in world.run("trading/checks.py").text
    logged = "".join(path.read_text() for path in (world.folder / "state/metrics").glob("api_*.jsonl"))
    assert "refused" not in logged


def ask(world: World, *words: str) -> Any:
    return world.run("memory/ask.py", *words)


@covers("AC106")
def test_an_agent_gets_only_what_it_asks_for(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    agent_lessons(world)
    monkeypatch.setenv("PAGE_GONE", "yes")
    found = ask(world, "find", "risk-manager", "dips").text.splitlines()
    assert 1 <= len(found) <= 8 and any("L90" in line for line in found) and not any("L91" in line for line in found)
    note = ask(world, "read", "risk-manager", "L90").text
    assert "keep dipping" in note and len(note.split()) <= 400
    lessons = ask(world, "lessons", "risk-manager").text
    assert all(key in lessons for key in ("L90", "L92", "L94")) and "L91" not in lessons and len(lessons.splitlines()) == 3
    assert len(ask(world, "rows", "decisions").text.splitlines()) == 10
    spy = ask(world, "rows", "decisions", "ticker=SPY").text.splitlines()
    assert len(spy) > 1 and all(json.loads(line)["ticker"] == "SPY" for line in spy) and json.loads(spy[0])["date"] >= json.loads(spy[1])["date"]


@covers("AC106")
def test_rows_made_from_orders_never_show_an_order_id(world: World) -> None:
    closed_put_spread(world)
    rows = ask(world, "rows", "trades", "ticker=SPY").text
    assert len(rows.splitlines()) == 2 and "order-" not in rows


@covers("AC106", "AC109")
def test_without_learnings_every_request_says_so(world: World) -> None:
    shutil.rmtree(world.folder / "records")
    for request in (("find", "risk-manager", "dips"), ("read", "risk-manager", "L90"), ("lessons", "risk-manager"), ("rows", "experiments")):
        answer = ask(world, *request)
        assert answer.code == 0 and len(answer.text.strip().splitlines()) == 1 and "nothing yet" in answer.text.lower()


@covers("AC109")
def test_the_public_copy_starts_with_an_empty_memory(world: World) -> None:
    world.set_minutes_to_close(MIDDAY)
    shutil.rmtree(world.folder / "records")
    assert world.run("memory/brain.py").code == 0 and world.run("memory/brain.py", "recall", "SPY").code == 0
    assert world.run("memory/standard.py", "check").code == 0
    assert world.ping().code == QUIET
    assert add_record(world, "idea", json.dumps(IDEA)).code == 0
    sample = ROOT / "tests/e2e/sample_records"
    for kind, name in (("experiment", "experiments.json"), ("lesson", "lessons.jsonl"), ("work", "ledger.jsonl")):
        text = (sample / name).read_text()
        first = json.loads(text)[0] if name.endswith(".json") else json.loads(text.splitlines()[0])
        assert add_record(world, kind, json.dumps(first)).code == 0, kind
    assert len(list((world.folder / "records").iterdir())) >= 4


def learnings(world: World) -> dict[str, str]:
    folder = world.folder / "records"
    return {str(path.relative_to(folder)): path.read_text() for path in sorted(folder.rglob("*")) if path.is_file()}


def packed(world: World, folder: Path) -> Path:
    target = folder / "learnings.tar.gz"
    assert world.run("memory/learnings.py", "pack", str(target)).code == 0
    return target


@covers("AC107")
def test_packing_and_unpacking_gives_back_the_same_learnings(world: World, tmp_path: Path) -> None:
    (world.folder / "state/alpaca_key_id").write_text("SECRETKEYID")
    before, target = learnings(world), packed(world, tmp_path)
    with tarfile.open(target) as pack:
        assert all(name == "records" or name.startswith("records/") for name in pack.getnames())
    shutil.rmtree(world.folder / "records")
    assert world.run("memory/learnings.py", "unpack", str(target)).code == 0
    assert learnings(world) == before and before


@covers("AC107")
def test_unpacking_keeps_a_newer_file_unless_told_to_replace_it(world: World, tmp_path: Path) -> None:
    target = packed(world, tmp_path)
    lessons = world.folder / "records/lessons.jsonl"
    old = lessons.read_text()
    lessons.write_text("")
    later = time.time() + 60
    os.utime(lessons, (later, later))
    kept = world.run("memory/learnings.py", "unpack", str(target))
    assert lessons.read_text() == "" and "lessons.jsonl" in kept.text
    assert world.run("memory/learnings.py", "unpack", str(target), "--replace").code == 0 and lessons.read_text() == old


@covers("AC107")
@pytest.mark.parametrize("name", ["../outside.txt", "/tmp/outside.txt", "memory/brain.py", "state/alpaca_key_id", "records/../ops/brain.py"])
def test_a_packed_file_that_writes_elsewhere_is_refused(world: World, tmp_path: Path, name: str) -> None:
    target, before = tmp_path / "bad.tar.gz", learnings(world)
    with tarfile.open(target, "w:gz") as pack:
        for member in ("records/lessons.jsonl", name):
            entry = tarfile.TarInfo(member)
            entry.size, entry.mtime = 3, int(time.time()) + 90
            pack.addfile(entry, io.BytesIO(b"bad"))
    done = world.run("memory/learnings.py", "unpack", str(target), "--replace")
    assert done.code == 1 and len(done.text.strip().splitlines()) == 1 and learnings(world) == before


@covers("AC108")
def test_the_aws_run_reads_the_learnings_from_the_private_store(world: World, tmp_path: Path) -> None:
    agent_lessons(world)
    aws_run(world, tmp_path, TEST_RUN)
    assert "risk-manager|L90" in tables(world)["fund-lessons"] and tables(world)["fund-experiments"]


@covers("AC108")
@pytest.mark.parametrize("how", ["missing", "broken"])
def test_unreadable_learnings_change_no_row_and_never_stop_the_run(world: World, tmp_path: Path, how: str) -> None:
    agent_lessons(world)
    aws_run(world, tmp_path, TEST_RUN)
    before = tables(world)
    closing(world, on=True)
    world.set_minutes_to_close(MIDDAY)
    world.hold_spread("SPY", close_cost=0.2)
    shutil.rmtree(tmp_path / "work")
    result = aws_run(world, tmp_path, TEST_RUN, TEST_RUN, learnings=how)
    after = tables(world)
    assert len(world.book["orders"]) == 1 and not result["failed"] and live_page(world)["value"]
    assert len([m for m in result["sent"] if "learnings" in m["Message"].lower()]) == 1
    assert all(after[name] == before[name] for name in ("fund-lessons", "fund-experiments", "fund-backtests", "fund-decisions", "fund-paper-trades", "fund-missed"))


@covers("AC110")
def test_the_ping_says_once_that_learnings_are_not_stored(world: World, tmp_path: Path) -> None:
    world.set_minutes_to_close(MIDDAY)
    packed(world, tmp_path)
    assert world.run("memory/learnings.py", "stored").code == 0
    assert "learnings" not in world.ping().text.lower()
    with (world.folder / "records/ledger.jsonl").open("a") as ledger:
        ledger.write((ROOT / "tests/e2e/sample_records/ledger.jsonl").read_text())
    first, second = world.ping(), world.ping()
    assert "learnings" in first.text.lower() and "learnings" not in second.text.lower() and first.code == QUIET
    packed(world, tmp_path)
    assert world.run("memory/learnings.py", "stored").code == 0 and "learnings" not in world.ping().text.lower()


@covers("AC106")
@pytest.mark.parametrize("request_words", [("find", "intern", "dips"), ("read", "risk-manager", "No such note"), ("read", "risk-manager", "L91"), ("rows", "secrets"),
                                           ("rows", "trades", "nonsense"), ("lessons",)])
def test_a_wrong_request_gets_one_plain_line(world: World, request_words: tuple[str, ...]) -> None:
    agent_lessons(world)
    answer = ask(world, *request_words)
    assert answer.code == 1 and len(answer.text.strip().splitlines()) == 1


@covers("AC106")
def test_each_agent_is_told_what_to_ask_and_when() -> None:
    for path in (ROOT / ".claude/agents").glob("*.md"):
        body = path.read_text().split("\n---\n", 1)[1]
        assert len(body.split()) < 130
        if path.stem not in ("crowd-panel", "event-analyst"):
            assert f"python3 fund.py ask find {path.stem}" in body and f"fund.py ask read {path.stem}" in body


def test_every_criterion_has_a_test() -> None:
    named = {found for path in (ROOT / "tests/e2e").glob("test_*.py") for line in re.findall(r"^@covers\((.+)\)$", path.read_text(), re.M) for found in re.findall(r"AC\d+", line)}
    assert named == CRITERIA


SEND_THE_ORDER = """
import json, sys
from trading import execute
order = json.loads(sys.argv[1])
cfg = json.load(open("config/desk.json"))
print(execute.execute(order["legs"], 1, order["quotes"], cfg, order["closing"], "floor", sleep=lambda _: None)["status"])
"""


def offered(world: World, legs: list[tuple[str, str, float]], closing: bool = True) -> list[float]:
    """Every limit price an unfilled two-leg order tried, as money received per share (negative = paid)."""
    order = {"legs": [{"symbol": s, "side": side} for s, side, _ in legs],
             "quotes": {s: {"bid": mid - 1, "ask": mid + 1} for s, _, mid in legs}, "closing": closing}
    world.book["orders_fill"] = False
    assert "unfilled" in world.run("-c", SEND_THE_ORDER, json.dumps(order)).text
    return [-float(o["limit_price"]) for o in world.book["orders"]]


def call_spread_sale(ticker: str = "SPY", days: int = 1) -> list[tuple[str, str, float]]:
    """A 80/83 call spread worth at least $3 with the stock at $100, quoted $2 wide on each leg."""
    return [(occ(ticker, days, "C", 80), "sell", 20.5), (occ(ticker, days, "C", 83), "buy", 17.5)]


@covers("AC55")
def test_a_spread_is_never_offered_far_below_its_certain_worth(world: World) -> None:
    prices = offered(world, call_spread_sale())
    assert prices and min(prices) >= 2.95


@covers("AC56")
def test_closing_never_offers_more_than_the_strike_distance(world: World) -> None:
    world.book["tickers"]["SPY"]["trade"]["p"] = 60.0
    prices = offered(world, [(occ("SPY", 20, "P", 87), "buy", 28.0), (occ("SPY", 20, "P", 82), "sell", 23.0)])
    assert prices and min(prices) >= -5.0


@covers("AC57", "AC58")
def test_no_floor_on_expiry_day_or_without_a_stock_price(world: World) -> None:
    assert min(offered(world, call_spread_sale(days=0))) < 2
    world.book["orders"] = []
    assert min(offered(world, call_spread_sale(ticker="ZZZ"))) < 2


@covers("AC59")
def test_entry_prices_are_as_before(world: World) -> None:
    legs = [(occ("SPY", 20, "C", 80), "buy", 20.5), (occ("SPY", 20, "C", 83), "sell", 17.5)]
    assert offered(world, legs, closing=False) == [-4.0, -4.5, -5.0]


NEW_FUNDS = ("DIA", "SMH", "XLF", "XLE", "XLK", "GLD", "TLT")
NEW_COMPANIES = ("META", "GOOGL", "AVGO", "JPM", "V", "COST", "HD", "CAT", "NFLX", "BAC", "KO", "ORCL", "CRM")
FIRST_NAMES = ("SPY", "QQQ", "IWM", "ANT", "NVDA", "AMD", "SPCX", "AAPL", "MSFT", "TSLA", "AMZN", "XLV", "IBB", "XBI", "LLY", "UNH", "JNJ")


@covers("AC60", "AC61")
def test_the_screen_covers_the_new_names_and_asks_only_companies_for_earnings(world: World) -> None:
    listed = json.loads((ROOT / "config/desk.json").read_text())["universe"]
    assert {u["symbol"] for u in listed} >= {*NEW_FUNDS, *NEW_COMPANIES, *FIRST_NAMES}
    assert all(u["sector"] and 0 < u["width"] <= 5 for u in listed)
    for ticker in (*NEW_FUNDS, *NEW_COMPANIES):
        world.list_ticker(ticker)
        width = next(u["width"] for u in listed if u["symbol"] == ticker)
        world.quote(occ(ticker, DAYS_TO_EXPIRY, "P", 87), 1.9, 1.94)
        world.quote(occ(ticker, DAYS_TO_EXPIRY, "P", 87 - width), 1.9 - 0.18 * width, 1.94 - 0.18 * width)
    found = candidates(world.ping())
    assert {*NEW_FUNDS, *NEW_COMPANIES} <= found.keys()
    asked = {ticker for ticker, c in found.items() if any("earnings date" in item for item in c["look_up"])}
    assert asked & {*NEW_FUNDS, *NEW_COMPANIES} == set(NEW_COMPANIES)


@covers("AC111")
@pytest.mark.parametrize("line", ["from reporting import metrics", "def late() -> None:\n    import memory.brain"])
def test_the_gate_refuses_an_import_from_a_higher_layer(world: World, line: str) -> None:
    clean = world.run("-c", "from quality import gate; print(gate.layer_problems())")
    assert clean.code == 0 and clean.text.strip().endswith("[]")
    (world.folder / "trading/extra.py").write_text(line + "\n")
    found = world.run("-c", "from quality import gate; print(gate.layer_problems())").text
    assert "trading/extra.py" in found and ("reporting" in found or "memory" in found)
    assert "layer_problems" in (ROOT / "quality/gate.py").read_text()


@covers("AC112")
@pytest.mark.parametrize(("busy", "pages", "alerts"), [(2, True, 0), (99, False, 1)])
def test_a_busy_page_host_is_asked_again_for_a_short_time(world: World, tmp_path: Path, busy: int, pages: bool, alerts: int) -> None:
    from reporting import publish_page
    result = aws_run(world, tmp_path, TEST_RUN, page_busy=busy)
    assert not result["failed"] and world.book_path.with_name("live.zip").exists() is pages
    if pages:
        assert len(aws_calls(world, "published")) == 1
    assert len([m for m in result["sent"] if "not published" in m["Message"]]) == alerts
    assert sum(publish_page.BUSY_WAITS) <= 25
    assert "amplify:ListJobs" in (ROOT / "cloud/exit-watch.json").read_text()


@covers("AC113")
def test_one_command_reaches_every_tool() -> None:
    import fund
    wrong = subprocess.run([sys.executable, "fund.py", "nothing"], cwd=ROOT, capture_output=True, text=True)
    assert wrong.returncode != 0 and all(name in wrong.stderr for name in fund.COMMANDS)
    for module in fund.COMMANDS.values():
        assert (ROOT / f"{module.replace('.', '/')}.py").exists(), module
