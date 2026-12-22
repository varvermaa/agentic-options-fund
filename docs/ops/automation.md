---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist]
read_when: deciding whether a task belongs to an agent or to code, or changing code you own
updated: 2026-12-22
---
# Code does the fixed work; agents own and tune the code (client rule, 2026-12-22)
TEST: same input must always give the same answer -> code. Did it by hand twice -> make it code.

## Owners (a test checks that every Python file is here)
| Code | Owner | Tuned toward |
|---|---|---|
| `antpaper/vrp.py`, `antpaper/pricing.py`, `antpaper/strategy.py`, `antpaper/learner.py`, `research/` | quant-researcher | strategy success rate, profit factor |
| `ops/experiment.py`, `ops/metrics.py`, `ops/results.py` | data-scientist | adopted changes that hold up in live paper trades |
| `ops/checks.py`, `ops/promote.py` | risk-manager | zero rule breaks, smallest drop from peak |
| `antpaper/events.py` | event-analyst | zero losses from missed events |
| `antpaper/execute.py`, `antpaper/broker.py`, `ops/test_trade.py`, `allocate.py` | execution-trader | fill rate, price against the limit |
| `antpaper/alpaca.py`, `antpaper/data.py`, `antpaper/__init__.py`, `ops/pipeline.py`, `pack.py` | data-engineer | failed calls, slow calls, complete raw data |
| `ops/sheet.py`, `ops/fund_report.py`, `ops/dashboard_data.py`, `ops/dashboard_docs.py` | data-analyst | sheet equals the logs, same day |
| `run_desk.py`, `run_daily.py`, `ops/docs.py`, `ops/talk.py`, `tests/` | code-engineer | failed sessions, AI cost of desk checks |

## Already code: do not redo by hand
structure -> `vrp.screen` | size, heat, sector -> `vrp.gate` | event before expiry -> `events.check` | daily risk list -> `ops/checks.py` | fills -> `python3 ops/checks.py fills` | TEST exits -> the ping | sheet rows -> `ops/sheet.py` | end of day -> `python3 ops/pipeline.py eod` | ledger and session log -> `ops/talk.py reply`

## Still judgment
event-analyst: find dates, read news. PM: approve or veto, debrief, approve code. Owners: what to improve next, from the metrics.
Passing `ops/sheet.py` output to the Google connector (Python has no Google login).

## Changing code you own
1. Name the metric and today's number. 2. Bug fix -> a test. Setting -> an experiment (`docs/ops/experiments.md`).
3. Touches entries, exits, size or orders -> risk-manager reviews. PM approves everything. 4. Tests pass -> commit. One change at a time.
! Client rules (risk limits, sizing ladder, exits, the 3-point volatility gap) change only on the client's word.

## Python or C++
Python. C++ only when a profile shows computation, not network, dominates.
MEASURED 2026-12-22: screen 4 ms at 17 tickers, 0.47 s at 1,700. Network is extrapolated from about 120 ms per call: 54 calls (6.5 s) at 17, 5,400 calls at 1,700.
LIMIT: Alpaca header says 200 requests (assumed per minute) -> about 26 minutes at 1,700 tickers, in any language.
FIRST FIX past about 100 tickers: batch or cache requests, or screen earlier.
FIRST C++ CANDIDATE: a large option backtest on saved data. Try multiprocessing and numpy first.
