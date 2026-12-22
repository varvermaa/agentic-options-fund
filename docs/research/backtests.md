---
owner: quant-researcher
audience: [portfolio-manager, quant-researcher, data-scientist]
read_when: judging a strategy against a benchmark, or before running a new backtest
updated: 2026-12-22
---
# Backtests (`research/backtest.py`, Feb 2024 - Dec 2026, Alpaca daily option prices)
METHOD: each Friday close sell a spread expiring 7 days out, strikes by delta from each option's own implied vol; mark daily at closes; take profit at 50% of credit, stop at 2x, else settle.
COSTS: $0.02 per leg each way + $0.05 per contract. 25% of the book at risk per trade; idle cash earns T-bills (4.35%). TAX: 32% short-term; Section 1256 (index options) 60/40 shown separately.

| Per month | SPY put spread 0.16-0.25 delta, 2% wide | Best QQQ/IWM condors |
|---|---|---|
| Before tax | +1.3% to +1.9% | +3% to +6% |
| After 32% tax | +0.9% to +1.3% | +2% to +4% |
| Worst month | about -20% to -24% | -18% to -60% |
| T-bills after tax | +0.25% | +0.25% |

BEAT T-BILLS after tax: 24 of 48 SPY variants, 50 of 96 QQQ/IWM variants. QQQ/IWM not adopted: few trades, deep worst months.
CAVEATS: one mostly rising market; daily closes, not quotes; many variants tried (overfitting risk).
[OPEN] XSP returned no history from Alpaca (check the expiry pattern). SPX/XSP would get 1256 tax treatment.
TABLES: `research/backtest_results_SPY.json`, `research/backtest_results_QQQ_IWM.json`. See L10.
