# Sprint 1: Mon 2026-12-21 to Fri 2026-12-25 (review Thu 2026-12-24, markets close Fri for Christmas)

Goal: first live trades executed cleanly, and one piece of research per seat that could make the fund
beat T-bills by more. Each task has a definition of done and a measure; results go in the seat's ledger.

| Seat (level) | Research task | Done when | Measured by |
|---|---|---|---|
| quant-researcher (opus:medium) | Test 1-day (next-day expiry) SPY and XSP put spreads on real option prices vs the weekly version; same costs and tax | Table in research/ with after-tax monthly return, worst month, trades | Beats or loses to weekly; proposal or "no change" |
| risk-manager (sonnet:medium) | Design a fund-level stress test: SPY -5% and -10% in a day, ANT -20%, with today's positions; max loss vs the fund limit | Script research/stress.py and one run on Monday's book | Gaps found in current limits (count) |
| event-analyst (sonnet:medium) | Build the 2027 Q1 calendar: Fed, CPI, jobs, ANT earnings (if announced), from official sources | config `events` entries proposed for both sleeves | Events confirmed by source; misses found later |
| code-engineer (sonnet:medium) | Add 1-day mode as a sleeve option behind a flag, with tests, no behavior change by default | PR-style diff summary, tests pass | Tests; zero errors in scheduled runs |
| execution-trader (haiku:medium) | Measure Alpaca paper fills: slippage vs model price per leg for every order this week | Table in ledger | Slippage % of spread; fill rate |
| crowd-panel (haiku:low) | Each day before the 3:40 run: 10 seats call SPY up/down tomorrow and ANT up/down | Calls logged by the PM | Hit rate vs coin flip after 20 calls |

Daily standup: written by the portfolio manager after the 3:40 pm run in meetings/<date>.md.
Sprint review: Thursday after the run (Friday is a holiday): scores 1-5 per seat with evidence,
sprints/sprint-01-review.json, then `python3 ops/promote.py sprints/sprint-01-review.json`.
- [ ] Benchmark: add SPY total-return line (after tax) next to T-bills in ops/fund_report.py, the dashboard and the sheet; measure: both lines in Dec 24 debrief. Owner: code-engineer.
- [ ] Strategy review vs S&P: quant-researcher compares weekly sleeve, desk v2 and SPY buy-and-hold on risk and return (30-45 DTE backtest); measure: written verdict by Dec 24.

