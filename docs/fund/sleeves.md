---
id: fund.sleeves
title: Capital sleeves and when a sleeve closes
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher]
read_when: checking capital, a sleeve's settings, or whether a sleeve should close
updated: 2026-12-20
summary: The $100k split: SPY $70k, ANT $5k, SGOV $25k, and the closing rules.
---
# Sleeves (fund: $100,000 paper on Alpaca)

| Sleeve | Capital | What | Settings | State |
|---|---|---|---|---|
| SPY index premium | $70,000 | Weekly SPY spreads, 6-10% of the sleeve at risk per trade | `config.json` + `sleeves/SPY.json` | `state/SPY/` |
| ANT single stock | $5,000 | Weekly ANT spreads | `config.json` | `state/` |
| T-bill reserve | $25,000 | SGOV (0-3 month T-bill ETF), bought by `allocate.py` | in `allocate.py` | `state/reserve/` |

Why: the SPY backtest (`docs/research/backtests.md`) beat T-bills after tax; ANT has no option history
to test and is kept small (one stock, and Claude is made by Anthropic); the reserve is a floor that
always earns T-bills and is never used for options.

## When a sleeve closes
- On watch when its rolling 3-month after-tax return trails T-bills.
- Closed after 6 months behind T-bills: no new entries, capital moves to the reserve.
- The fund closes if every option sleeve is closed.
- Fund drawdown over 15% of $100k: all sleeves HALT until the portfolio manager writes a lesson and a fix.

## Fund-level risk
Sum of open max losses across sleeves must stay under 15% of the fund ($15,000). The risk manager checks it.
