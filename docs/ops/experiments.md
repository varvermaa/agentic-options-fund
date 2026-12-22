---
id: ops.experiments
title: Experiments on the target metrics
owner: data-scientist
audience: [data-scientist, quant-researcher, risk-manager, portfolio-manager, data-engineer]
read_when: proposing, running or judging a change to a desk setting
updated: 2026-12-22
summary: Register first, test on saved days, the bar rises with every try, then paper trades at the smallest size.
---
# Experiments

1. **Register before looking:** `python3 ops/experiment.py register <id> <metric> '<json change>' <hypothesis>`.
2. **Run on saved days:** `python3 ops/experiment.py run <id>`: the current settings against the change, same days, same costs.
3. **Adopt only if** each side has 20+ closed trades, the change is better in both halves of the period, and the difference passes a
   5% test divided by the number of registered experiments.
4. **Then** risk-manager review, portfolio-manager approval, a changelog row, and probation size in live paper trades (0.5% of equity).
5. **Roll back** if the next 10 live trades do worse than the old setting did.

Why the bar rises: trying many settings and keeping the best one finds luck (Bailey and Lopez de Prado, the Deflated Sharpe Ratio, 2014).
Locked: risk limits, sizing ladder, exits, the 3-point gap, the 20-day range rule, and anything outside 30-45 days or 0.15-0.25 delta.

Limits: one saved day per trading day, about 38 days per trade, so the first verdict is months away. Moves inside a day are not
seen. The 30-45 day backtest on bought or public option history would shorten this; it is still open (sprint 1).
