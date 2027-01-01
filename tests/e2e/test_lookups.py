"""Lookups and seat tasks get market facts from Python, so no connector call is needed."""

import json

import pytest

from tests.e2e.world import DAYS_TO_EXPIRY, World, occ

TASK = {"goal": "Any reason to veto SPY?", "done_when": "every date has a source", "answer": {"verdict": "veto or not"}, "tickers": ["SPY"]}


@pytest.mark.parametrize(("lookup", "expected"), [("account", "equity 100000"), ("positions", "SGOV qty 249"), ("orders", "none"), ("quote SPY", "SPY 100.0"),
                                                  ("news SPY", "SPY rival slumps")])
def test_each_lookup_prints_short_lines(world: World, lookup: str, expected: str) -> None:
    result = world.run("reporting/market.py", *lookup.split())
    assert result.code == 0 and expected in result.text and len(result.text) < 300


def test_an_option_quote_shows_price_and_delta(world: World) -> None:
    symbol = occ("SPY", DAYS_TO_EXPIRY, "P", 87)
    assert f"{symbol} bid 1.78 ask 1.82 delta -0.19" in world.run("reporting/market.py", "quote", symbol).text


def test_the_event_analysts_task_carries_the_news(world: World) -> None:
    task_id = world.run("agents/talk.py", "ask", "event-analyst", json.dumps(TASK)).text.splitlines()[0]
    assert "SPY rival slumps" in (world.folder / f"state/talk/{task_id}.md").read_text()


def test_lookups_never_change_the_account(world: World) -> None:
    for lookup in ("positions", "orders", "news SPY"):
        world.run("reporting/market.py", *lookup.split())
    assert world.desk_orders("") == []
