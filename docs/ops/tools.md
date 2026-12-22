---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist]
read_when: you are about to call a plugin or MCP tool, or change a seat's tool list
updated: 2026-12-22
---
# Tools by seat (read-only unless stated)
! T1 ORDERS only through Python (H8). Banned for every seat: Alpaca MCP `place_*`, `cancel_*`, `replace_order_by_id`, `close_*`, `exercise_*`, `update_account_config`.
! T2 ValuEdge write tools (portfolio, watchlist, alerts) are banned: it is the client's account.
! T3 Headroom inputs come from real quotes; rate, IV and dividend are not built in.

quant-researcher: Alpaca MCP `get_option_chain`, `get_option_snapshot`, `get_option_bars`, `get_stock_bars`, `get_index_values`; Headroom `black_scholes`, `implied_volatility`, `options_pnl_at_expiry`, `options_pnl_before_expiry`, `expectancy_and_risk_of_ruin`, `annualized_return`, `position_size`; ValuEdge `preview_backtest`, `run_backtest`, `get_backtest_result`, `list_saved_backtests`, `get_historical_stock_prices`, `get_stock_technicals`
risk-manager: Alpaca MCP `get_account_info`, `get_all_positions`, `get_orders`, `get_portfolio_history`, `get_option_snapshot`, `get_clock`; Headroom `options_pnl_at_expiry`, `black_scholes`, `position_size`, `expectancy_and_risk_of_ruin`
event-analyst: SEC Daily `company_events`, `search_filings`, `compare_filings`, `read_filing`, `get_filing`, `company_financials`, `ipos`, `get_sec_news`; Alpaca MCP `get_calendar`, `get_clock`, `get_news`, `get_corporate_actions`; ValuEdge `get_stock_market_news`, `get_market_briefing`; web search and fetch
execution-trader: Alpaca MCP `get_orders`, `get_order_by_id`, `get_option_latest_quote`, `get_account_info`, `get_all_positions`, `get_clock`
data-analyst: Google Sheets `get_values`, `get_spreadsheet`, `update_values`, `update_formulas`, `update_spreadsheet` (writes), on the client's log sheet only
portfolio-manager: all of the above
code-engineer, crowd-panel, data-engineer, data-scientist: none

## Limits
Alpaca MCP: same paper account (PA378MV9Y); a second view beside the Python numbers; report a mismatch, do not fix it.
SEC Daily: ANT has only IPO filings so far (no 10-Q, earnings date unknown); lock-up ends 2027-05-17. Missing event = "unknown", not "none".
Headroom: exact at expiry, a Black-Scholes estimate before it. Agreed with Python on 2026-12-20 apart from $1.30 of open fees per spread.
ValuEdge backtests: stocks and ETFs only, not option spreads; `run_backtest` saves into the client's account, so only for a real question.
AIResearch: blocked by the proxy. pyvar-market-risk: a skill, only when the desk holds positions.
