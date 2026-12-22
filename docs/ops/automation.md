---
id: ops.automation
title: What is code, who owns it, and how it evolves
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, risk-manager, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist]
read_when: deciding whether a task belongs to an agent or to code, or changing code you own
updated: 2026-12-22
summary: Fixed steps run as Python; each file has one owner who tunes it toward a metric; agents keep only judgment.
---
# Code does the fixed work, agents own the code (client rule, 2026-12-22)

If the same input must always give the same answer, it is code. An agent that does such a step twice by hand turns it into
code. Agents spend their calls on judgment and on improving the code they own.

## Owners (every Python file has one; a test checks this table)
| Code | Owner | Tuned toward |
|---|---|---|
| `antpaper/vrp.py`, `antpaper/pricing.py`, `antpaper/strategy.py`, `antpaper/learner.py`, `research/` | quant-researcher | strategy success rate, profit factor |
| `ops/experiment.py`, `ops/metrics.py`, `ops/results.py` | data-scientist | adopted changes that hold up in live paper trades |
| `ops/checks.py`, `ops/promote.py` | risk-manager | zero rule breaks, smallest drop from peak |
| `antpaper/events.py` | event-analyst | zero losses from missed events |
| `antpaper/execute.py`, `antpaper/broker.py`, `ops/test_trade.py`, `allocate.py` | execution-trader | fill rate, price against the limit |
| `antpaper/alpaca.py`, `antpaper/data.py`, `antpaper/__init__.py`, `ops/pipeline.py`, `pack.py` | data-engineer | failed calls, slow calls, complete raw data |
| `ops/sheet.py`, `ops/fund_report.py`, `ops/dashboard_data.py`, `ops/dashboard_docs.py` | data-analyst | sheet equals the logs, same day |
| `run_desk.py`, `run_daily.py`, `ops/docs.py`, `tests/` | code-engineer | failed sessions, AI cost of desk checks |

## Moved from agents to code on 2026-12-22
| Was an agent's job | Now |
|---|---|
| Structure review: trend, strikes, bid-ask, credit, 20-day range | `vrp.screen` |
| Risk review: size, heat, sector | `vrp.gate` |
| Is an event before expiry? | `events.check` on `events.json` |
| Daily risk PASS/FAIL list | `ops/checks.py`; a FAIL blocks new entries that day |
| Fill and slippage report | `python3 ops/checks.py fills` |
| Closing a TEST spread at its exit rule | the hourly ping |
| Working out sheet rows and cells | `ops/sheet.py` |
| End of day: tests, docs, backup, commit, push | `python3 ops/pipeline.py eod` |

## Still an agent's job
- event-analyst: find dates and read news. Official pages change shape, and news needs reading.
- portfolio-manager: final approve or veto of a candidate, debrief, approving code changes.
- Every owner: decide what to improve next, from the metrics.
- Passing `ops/sheet.py` output to the Google connector. Python has no Google login here.

## How an owner changes code
1. Name the metric and the number today. 2. A bug fix needs a test. A setting change needs an experiment (`docs/ops/experiments.md`).
3. The risk manager reviews anything that touches entries, exits, size or orders; the portfolio manager approves.
4. Tests pass, then commit. One change at a time, so its effect can be measured.
Client rules (risk limits, sizing ladder, exits, the 3-point volatility gap) change only on the client's word.

## Python or C++
Python everywhere for now. Move a step to C++ only when a profile shows the computation, not the network, takes most of the time.
Measured 2026-12-22: screening all 17 tickers takes 4.5 ms of Python; one Alpaca call takes about 120 ms (median of 89). C++ would save
under 5 ms a day. First candidate if that changes: a large option backtest.
