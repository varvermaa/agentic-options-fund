---
owner: data-scientist
audience: [data-scientist, quant-researcher, risk-manager, portfolio-manager, data-engineer]
read_when: proposing, running or judging a change to a desk setting
updated: 2026-12-22
---
# Experiments
1. REGISTER before looking: `python3 ops/experiment.py register <id> <metric> '<json change>' <hypothesis>`
2. RUN: `python3 ops/experiment.py run <id>`: current settings vs the change, same saved days, same costs.
3. ADOPT only if: 20+ closed trades per side, better in both halves of the period, and passes a 5% test divided by the number of registered experiments.
4. THEN: risk-manager review -> PM approval -> changelog row -> live paper at probation size (0.5% of equity).
5. ROLL BACK if the next 10 live trades do worse than the old setting did.
WHY THE BAR RISES: keeping the best of many tries finds luck (Bailey and Lopez de Prado, Deflated Sharpe Ratio, 2014).
! LOCKED: risk limits, sizing ladder, exits, 3-point gap, 20-day range rule, anything outside 30-45 days or 0.15-0.25 delta.
LIMITS: one saved day per trading day, about 38 days per trade -> first verdict is months away. Moves inside a day are not seen.
[OPEN] 30-45 day backtest on public or bought option history would shorten this (sprint 1).
