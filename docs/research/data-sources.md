---
id: research.data
title: Data sources: what works, what is blocked
owner: quant-researcher
audience: [portfolio-manager, quant-researcher, code-engineer, execution-trader]
read_when: fetching market data or wondering why a source fails
updated: 2026-12-20
summary: Alpaca feeds and history, and the sources that are blocked from this machine.
---
# Data sources

| Need | Source | Notes |
|---|---|---|
| Option quotes and greeks | Alpaca `data.alpaca.markets/v1beta1/options/snapshots/<SYM>`, feed `indicative` | Free; derived from OPRA, not exact quotes |
| Stock price | Alpaca stock snapshot, feed `iex` | Paper-only plans get IEX |
| Daily history | Alpaca bars, feed `sip` (older than 15 min) else `iex`; use `adjustment=raw` with options | L10 |
| Option history | Alpaca option bars (daily, since Feb 2024) | Trade prices, not quotes |
| Contracts, clock, orders | `paper-api.alpaca.markets/v2/...` | Paper only |

Replay any decision from its saved data (no orders):
`python3 run_daily.py --sleeve SPY --snap state/SPY/raw/<stamp>_snap.json.gz --now "<YYYY-MM-DD HH:MM ET>"`.

Blocked from this cloud machine: Cboe delayed quotes (Cloudflare bot wall, L6), Yahoo Finance, Nasdaq,
Alpha Vantage. Do not work around bot walls. Docs site docs.alpaca.markets is not reachable; the Alpaca
Python SDK source (PyPI) shows the request formats.
