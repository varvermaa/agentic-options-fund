---
id: research.backtests
title: Backtest results and caveats
owner: quant-researcher
audience: [portfolio-manager, quant-researcher]
read_when: judging a strategy against T-bills, or before running a new backtest
updated: 2026-12-20
summary: Weekly SPY/QQQ/IWM spread backtests on real 2024-2026 option prices, after costs and tax.
---
# Backtests (`research/backtest.py`, Feb 2024 - Dec 2026, Alpaca daily option prices)

Method: sell a spread each Friday close on the expiry 7 days out, strikes by delta from each option's
own implied vol; mark daily at closing prices; take profit at 50% of credit, stop at 2x, else settle.
Costs: $0.02 per leg each way plus $0.05 per contract. A $1,000-style book risks 25% per trade; idle
cash earns T-bills (4.35%). Tax: 32% short-term; Section 1256 (index options) 60/40 shown separately.

| Result (per month) | SPY put spread 0.16-0.25 delta, 2% wide | Best QQQ/IWM condors |
|---|---|---|
| Before tax | +1.3% to +1.9% | +3% to +6% |
| After 32% tax | +0.9% to +1.3% | +2% to +4% |
| Worst month | about -20% to -24% | -18% to -60% |
| T-bills after tax | +0.25% | +0.25% |

- 24 of 48 SPY variants and 50 of 96 QQQ/IWM variants beat T-bills after tax.
- Caveats: one mostly rising market; daily closes, not quotes; many variants tried (overfitting risk);
  the best QQQ/IWM results have few trades and deep worst months. Not adopted.
- XSP returned no history from Alpaca (expiry pattern to check). SPX/XSP would get 1256 tax treatment.
- Lesson L10: the first run used dividend-adjusted prices and showed a false +15%/month.
- Tables: `research/backtest_results_SPY.json`, `research/backtest_results_QQQ_IWM.json`.
