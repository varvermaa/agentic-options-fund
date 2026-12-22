---
owner: quant-researcher
audience: [portfolio-manager, quant-researcher, code-engineer, execution-trader, data-engineer, data-scientist]
read_when: fetching market data or wondering why a source fails
updated: 2026-12-22
---
# Data sources
OPTION QUOTES, GREEKS: `data.alpaca.markets/v1beta1/options/snapshots/<SYM>`, feed `indicative`; free, derived from OPRA, not exact quotes
STOCK PRICE: Alpaca stock snapshot, feed `iex` (all a paper-only plan gets)
DAILY HISTORY: Alpaca bars, feed `sip` (older than 15 min), else `iex`; ! `adjustment=raw` with options (L10)
OPTION HISTORY: Alpaca option bars, daily, since Feb 2024; trade prices, not quotes
CONTRACTS, CLOCK, ORDERS: `paper-api.alpaca.markets/v2/...`
REPLAY (no orders): `python3 run_daily.py --sleeve SPY --snap state/SPY/raw/<stamp>_snap.json.gz --now "<YYYY-MM-DD HH:MM ET>"`
BLOCKED from this machine: Cboe (bot wall, L06), Yahoo Finance, Nasdaq, Alpha Vantage, docs.alpaca.markets (the Alpaca Python SDK source on PyPI shows the request formats). ! Do not work around bot walls.
