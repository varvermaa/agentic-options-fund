---
owner: portfolio-manager
audience: [portfolio-manager]
read_when: looking for past portfolio-manager work
updated: 2026-12-22
---
# portfolio-manager ledger (newest last; written by the PM)

### 2026-12-20 - Ledger opened
- Scenario: n/a
- Files read: none
- Steps: ledger created by the portfolio manager.
- Outcome: n/a
- Next time: follow the current approach.

### 2026-12-20 - Client challenge: beat T-bills or close; use the full $100k
- Scenario: SPY buy|flat (7-day IV 11% vs 10-day realized 27%); ANT neutral|up.
- Files read: none (pre-hierarchy)
- Steps: (1) checked Alpaca: SPX, XSP, SPY, QQQ, IWM options listed, daily option bars since Feb 2024;
  (2) wrote research/backtest.py and tested 48 SPY weekly spread variants; (3) first run showed +15%/month,
  traced to dividend-adjusted prices, fixed (L10); (4) corrected run: 24 of 48 beat T-bills after tax;
  (5) split the fund into SPY $70k / ANT $5k / SGOV $25k; (6) queued 249 SGOV for Monday's open;
  (7) made the learner scenario-aware with retire/probation/preferred; (8) opened ledgers for every seat.
- Outcome: pending. Judge on 2027-03-20: fund after-tax return vs T-bills and max drawdown.
- Next time: treat any backtest result above +5%/month as a bug until it is traced.

### 2026-12-20 - Docs hierarchy; trading starts Monday with a daily 3-line debrief
- Scenario: n/a (weekend)
- Files read: AGENT.md, TEAM.md, PLAYBOOK.md, ledgers (all migrated)
- Steps: (1) split AGENT.md, TEAM.md, PLAYBOOK.md into small docs with headers under docs/ (fund, rules,
  playbook, research, ops, lessons); (2) one folder per seat: ROLE.md, LEDGER.md, history.md; (3) agent
  files now boot from their card; (4) ops/docs.py builds reading maps and APPENDIX.md and learns from
  "Files read:"; (5) ops/fund_report.py prints the debrief numbers; (6) scheduled runs follow
  docs/ops/daily-run.md and end with a debrief of at most 3 lines.
- Outcome: pending. Judge after sprint 1: did seats open only what they needed (Files read lines),
  and did any doc overflow or go unread?
- Next time: when a seat asks for a fact twice, give that fact a home doc with a clear "read_when".

### 2026-12-21 - Decision on the ANT test spread (client: "you make your own decisions")
- Scenario: n/a (strategy test, not a desk trade)
- Files read: antpaper/vrp.py (exit_signal)
- Steps: filled Mon 09:30 at 1.50 credit (limit 1.07); at 11:30 cost to close about 2.67, loss 1.17/sh (-$117). D7 stop is a loss of 1.75x credit = 2.63/sh, so not triggered; max loss capped near $351.
- Outcome: pending (HOLD, no order sent; re-check each ping; if the loss reaches 2.63/sh close it by the rule, else expire Dec 31 or close at 7 DTE)
- Next time: test trades are outside the auto-exit book, so the PM must check them by hand each ping.

### 2026-12-22 - Ping now watches TEST spreads
- Scenario: n/a (operations)
- Files read: run_desk.py, ops/test_trade.py, docs/ops/desk-run.md
- Steps: on Dec 21 the PM promised hourly checks of the ANT test spread but only read QUIET, which skipped tests; the debrief then quoted a stale 11:30 mark. Added a D7 watch (alert only) to the ping, and `test_trade.py close`.
- Outcome: success for the watch (30 tests, live ping prints the test P&L); pending for the close command (not yet used on a live order)
- Next time: QUIET only covers what the script checks; quote marks taken at the time of the debrief.

### 2026-12-22 - Firm scorecard and guardrails
- Scenario: n/a (operations)
- Files read: run_desk.py, ops/test_trade.py, antpaper/alpaca.py, docs/ops/desk-run.md
- Steps: client asked for success rate (primary), revenue per order and total (secondary), agent health and missed-change losses by pipeline stage (guardrails). Added ops/metrics.py, call timing in alpaca.request, session logs, missed-check detection, a once-a-day GUARDRAIL wake. Tagged the open ANT test trade at event-check (L14).
- Outcome: success (33 tests, live ping and report work); p95 verdicts pending, they need 50 calls per kind from an earlier day
- Next time: log every seat call with `ops/metrics.py session`; tag each losing trade before the debrief.

### 2026-12-22 - Strategy is the scored unit
- Scenario: n/a (operations)
- Files read: ops/metrics.py, run_desk.py, docs/ops/metrics.md
- Steps: client will deploy combinations of trades; primary metric is now winning strategies / closed strategies. Linked trades score as one result when the last one closes; closed trades cannot be regrouped.
- Outcome: success (33 tests, live report works); no strategy closed yet
- Next time: set `strategy_id` and `strategy_name` in the decision JSON whenever trades belong together.

### 2026-12-22 - Six more metrics, agents own code, three hires
- Scenario: n/a (operations)
- Files read: antpaper/vrp.py, run_desk.py, ops/metrics.py, docs/ops/desk-run.md, all role cards
- Steps: added return vs S&P, drawdown, profit factor, rule breaks, consistency, AI cost, with sheet logs and a formula Dashboard. Moved structure, risk and date checks, daily risk list, TEST exits, sheet rows and end of day into code. Hired data-analyst, data-engineer, data-scientist. Gave every Python file an owner.
- Found: my notes made any Fed or CPI date a veto, which the client's directive does not say; appending to the sheet pushed formulas down; raw option days were not in the backup. All three fixed.
- Outcome: success (44 tests, live dry run, 9 of 9 consistency cases); no strategy closed yet
- Next time: compare written procedures with the client's own words before building on them.

### 2026-12-22 - Docs rewritten for talking to seats
- Scenario: n/a (operations)
- Files read: all docs and role cards, ops/docs.py, run_desk.py, ops/test_trade.py, ops/checks.py
- Steps: client asked for documents that make team conversation work best. One fact per line; one task file out, one checked JSON reply back (`ops/talk.py`). Ran three live conversations: event-analyst, risk-manager, data-engineer.
- Found: TEST spreads near expiry were not flagged by the risk check; the raw archive was 89% of local time in the screen (now about 5x faster, 17 of 17 files read back identical). Both fixed. C++ would not help: the API limit is the bottleneck.
- Outcome: success (tests and docs build pass); lower token use is not measured, only document size (-37%)
- Next time: have a seat use a new format on real work before calling it done.
