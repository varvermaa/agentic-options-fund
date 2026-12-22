"""Who owns what, what the client locked, and what each wake reason needs: the facts agents and code share."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple

type Model = Literal["haiku", "sonnet", "opus"]

SHEET_ID: Final = "1g5uiPmob7Sd2bCi6PYdf2kkAolEgbi0UH1DXwH1gVRU"
BACKUP_ARTIFACT: Final = "e92b84c5-0a18-4361-b898-9f42fa5f5e1d"
MAX_FUND_LOSS_AT_RISK: Final = 15_000
RESERVE_TARGET: Final = 25_000

LIMITS_ONLY_THE_CLIENT_CHANGES: Final[Mapping[str, Any]] = {
    "risk_per_trade_frac": 0.1,
    "max_heat_frac": 0.1,
    "max_positions_per_sector": 1,
    "min_iv_rv_spread": 0.03,
    "require_support": True,
    "take_profit_frac": 0.5,
    "stop_loss_mult": 1.75,
    "exit_dte": 7,
    "earned_sizing": {
        "probation_risk_frac": 0.005,
        "tiers": [{"min_trades": trades, "risk_frac": risk} for trades, risk in ((3, 0.02), (6, 0.04), (9, 0.06), (12, 0.08), (15, 0.1))],
        "min_win_rate": 0.7,
        "min_profit_factor": 1.5,
        "demote_after_losses": 3,
        "demote_window": 5,
    },
}


def changed_client_limits(desk_settings: Mapping[str, Any]) -> list[str]:
    return [name for name, agreed in LIMITS_ONLY_THE_CLIENT_CHANGES.items() if desk_settings.get(name) != agreed]


class Seat(NamedTuple):
    job: str
    owns: tuple[str, ...] = ()
    connector_tools: tuple[str, ...] = ()
    has_shell: bool = True
    edits_code: bool = True


def _alpaca(*tools: str) -> tuple[str, ...]:
    return tuple(f"mcp__Alpaca_Paper_Trading__{t}" for t in tools)


def _calculators(*tools: str) -> tuple[str, ...]:
    return tuple(f"mcp__Headroom_Desk_trading_calculators__{t}" for t in tools)


def _valuedge(*tools: str) -> tuple[str, ...]:
    return tuple(f"mcp__ValuEdge_-_Stock_Research_Portfolio_Analysis__{t}" for t in tools)


PORTFOLIO_MANAGER: Final = "portfolio-manager"
SEATS: Final[Mapping[str, Seat]] = {
    PORTFOLIO_MANAGER: Seat("Runs the fund daily, writes the tests, approves every change", ("tests/", "schema.graphql", "antpaper/firm.py", "antpaper/contract.py")),
    "quant-researcher": Seat(
        "Volatility research, backtests and strategy code; proposes, never trades",
        ("antpaper/vrp.py", "antpaper/pricing.py", "antpaper/strategy.py", "antpaper/learner.py", "research/"),
        _alpaca("get_option_chain", "get_option_snapshot", "get_option_bars", "get_stock_bars", "get_index_values")
        + _calculators("black_scholes", "implied_volatility", "options_pnl_at_expiry", "options_pnl_before_expiry", "expectancy_and_risk_of_ruin", "position_size")
        + _valuedge("preview_backtest", "get_backtest_result", "get_historical_stock_prices", "get_stock_technicals"),
    ),
    "risk-manager": Seat(
        "Independent limit checks; a FAIL stops new entries; reviews changes to entries, exits, size and orders",
        ("ops/checks.py", "ops/promote.py"),
        _alpaca("get_account_info", "get_all_positions", "get_orders", "get_portfolio_history", "get_option_snapshot", "get_clock")
        + _calculators("options_pnl_at_expiry", "black_scholes", "position_size", "expectancy_and_risk_of_ruin"),
    ),
    "event-analyst": Seat(
        "Finds earnings, Fed, CPI and jobs dates from official sources and reads the news on a ticker",
        ("antpaper/events.py", "events.json"),
        tuple(f"mcp__SEC_Daily__{t}" for t in ("company_events", "search_filings", "compare_filings", "read_filing", "get_filing", "company_financials", "ipos", "get_sec_news"))
        + _alpaca("get_calendar", "get_clock", "get_news", "get_corporate_actions")
        + _valuedge("get_stock_market_news", "get_market_briefing"),
        has_shell=False,
        edits_code=False,
    ),
    "code-engineer": Seat("Builds approved changes until the tests pass", ("run_desk.py", "run_daily.py", "ops/brief.py", "ops/talk.py", "ops/gate.py", "ops/blast_radius.py",
                                                                      "ops/generate_contract.py", "antpaper/validate.py")),
    "execution-trader": Seat(
        "Fill rate, slippage and the price ladder",
        ("antpaper/execute.py", "antpaper/broker.py", "ops/test_trade.py", "allocate.py"),
        _alpaca("get_orders", "get_order_by_id", "get_option_latest_quote", "get_account_info", "get_all_positions", "get_clock"),
    ),
    "crowd-panel": Seat("One independent voice in a simulated crowd; an echo of its inputs, never evidence", has_shell=False, edits_code=False),
    "data-analyst": Seat(
        "The client's Google Sheet: every log tab and the Dashboard",
        ("ops/sheet.py", "ops/fund_report.py", "ops/dashboard_data.py", "ops/dashboard_docs.py"),
        tuple(f"mcp__Google_Sheets__{t}" for t in ("get_values", "get_spreadsheet", "update_values", "update_formulas", "update_spreadsheet")),
    ),
    "data-engineer": Seat("Market-data capture, quality, latency and backups", ("antpaper/alpaca.py", "antpaper/data.py", "antpaper/__init__.py", "ops/pipeline.py", "pack.py")),
    "data-scientist": Seat("Designs and judges experiments on the target metrics", ("ops/experiment.py", "ops/metrics.py", "ops/results.py")),
}


def owner_of(file: str) -> str | None:
    return next((name for name, seat in SEATS.items() if any(file == owned or (owned.endswith("/") and file.startswith(owned)) for owned in seat.owns)), None)


WAKE_STEPS: Final[Mapping[str, str]] = {
    "CANDIDATES": "ask event-analyst about each look_up date and the news; record dates with antpaper/events.py; argue once against; write state/desk/decision.json "
    "(type Decision in schema.graphql; default VETO); python3 run_desk.py execute state/desk/decision.json",
    "EXIT": "already done by code; read the notes; an unfilled exit is sent again next hour",
    "TEST_EXIT": "already done by code; tell the client",
    "GUARDRAIL": "python3 ops/metrics.py report; fix the cause; name it in the debrief",
    "ALARM": "fix this first; python3 ops/checks.py repeats the risk checks",
    "DEBRIEF": "tell the client in at most 3 lines; then python3 ops/pipeline.py eod and upload the files it lists",
}

RULES: Final[Mapping[str, str]] = {
    "R1-R8": "antpaper/strategy.py:decide_entry",
    "R9-R13": "antpaper/strategy.py:decide_exit",
    "R14": "antpaper/execute.py:net_at",
    "R15": "run_daily.py:main",
    "R16": "antpaper/execute.py:price_ladder",
    "R17": "antpaper/learner.py:choose",
    "D1-D3": "antpaper/vrp.py:screen",
    "D4": "antpaper/vrp.py:earned_risk_frac",
    "D5-D6": "antpaper/vrp.py:gate",
    "D7": "antpaper/vrp.py:exit_signal",
    "D8": "antpaper/events.py:check",
    "H1": "antpaper/alpaca.py:_request",
}


def file_of_rule(rule: str) -> Path:
    return Path(RULES[rule].split(":")[0])
