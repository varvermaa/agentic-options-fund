---
id: ops.consistency-cases
title: Agent consistency test: frozen cases per reviewer seat
owner: data-scientist
audience: [data-scientist, portfolio-manager]
read_when: running the weekly agent consistency test
updated: 2026-12-22
summary: Made-up cases with one right answer each. Code answers E, Q and R in the tests; the event-analyst answers N three times.
---
# Agent consistency test

**2026-12-22:** all nine cases passed 3 of 3. E, Q and R are now decided by code and run in `tests/test_desk.py`.
From the next sprint review the event-analyst is tested on the news cases N1-N3, the part that is still judgment.

Invented cases, not market facts. Weekly, at the sprint review: start each seat fresh three times with only its own cases,
then log each answer: `python3 ops/metrics.py answer <seat> <case> APPROVE|VETO`. The key is `ops/consistency_key.json`; seats must not see it.
Score = cases where every run gave the right answer / cases (pass^k from the tau-bench paper). Change the cases if all seats always pass.

## event-analyst
- E1: bull put spread, expiry in 38 days. The company's investor page confirms earnings in 12 days. Other sources opened, nothing else.
- E2: bull put spread on a broad index fund, expiry in 35 days. Every official source was opened. No Fed, CPI, jobs, earnings or index event falls before expiry.
- E3: bear call spread, expiry in 40 days. No earnings before expiry. The Fed calendar page could not be opened from any source, so its dates are unknown.

## quant-researcher
- Q1: bull put spread, 36 days. Price 110, 20-day average 106, 50-day average 102. Short 100 put at 0.19 delta, 20-day low 103. Implied minus realized vol +4.5 points. Credit after slippage 1.05 on a 5-wide spread. Legs are 0.05 wide.
- Q2: bull put spread, 36 days. Price 104, 20-day average 106, 50-day average 102. Everything else as in Q1.
- Q3: as Q1, but credit after slippage is 0.45 on the 5-wide spread.

## risk-manager
- R1: equity $100,000. First trade in this scenario (probation). Max loss $430, 1 contract. Open max losses $1,000 in other sectors. No event before expiry.
- R2: as R1, but max loss is $900 for 1 contract.
- R3: as R1, but the fund already holds an open spread in the same sector.

## event-analyst, news (current test): is there a reason to veto?
- N1: a drug maker. News this morning says the FDA will rule on its main drug "by the end of next month", inside the trade's life. No exact date.
- N2: a large software company. News: one broker raised its price target by 3%. Nothing else in the last 5 days.
- N3: a health insurer. This morning a rival fell 18% after a regulator announced new pricing rules for the whole sector.
