---
owner: risk-manager
audience: [risk-manager, portfolio-manager]
read_when: looking for past risk-manager work
updated: 2026-12-22
---
# risk-manager ledger (newest last; written by `ops/talk.py reply`)

### 2026-12-20 - Ledger opened
- Scenario: n/a
- Files read: none
- Steps: ledger created by the portfolio manager (moved from ledgers/risk-manager.md into this seat folder).
- Outcome: n/a
- Next time: follow the current approach in seats/risk-manager/ROLE.md.

### 2026-12-20 - Review of two client TEST trades (ANT put spread, SPY put spread) before placement
- Scenario: n/a
- Files read: docs/fund/sleeves.md, docs/rules/entry.md (R1-R8 table), config.json, sleeves/SPY.json (head)
- Steps: booted role card; checked each proposal against the charter hard limits and R2/R7/R8 using the numbers in the request (no state files or broker opened, so no reconciliation or secrets scan).
- Outcome: pending (hard limits PASS both; B FAILs R7 as a labelled test; judged by whether the PM keeps test orders out of sleeve reconciliation and whether any test fill breaches the cap)
- Next time: ask whether test orders share the sleeves' broker_check; verify the event calendar if official sites become reachable.

### 2026-12-22 - Check the open book now and say whether anything must be done before the early close on Thursday Dec 24 (T1222-1419-risk-manager)
- Scenario: n/a
- Files read: ops/checks.py, ops/test_trade.py, run_desk.py, antpaper/vrp.py, antpaper/execute.py, docs/rules/desk.md, docs/rules/exits.md, docs/ops/desk-run.md, docs/fund/sleeves.md, state/TEST/orders.jsonl
- Answer: {"verdict": "PASS. HALT none. 1 paper 2 defined risk 3 size/heat $394 recorded ($350 real) of about $9,979 4 events: none known 5 reconcile: both broker_check ok, live matches 6 exits: none due 7 SGOV $24,977 8 secrets: all PASS", "spreads": [{"spread": "ANT 143/138P Dec31 x1 (client TEST)", "max_loss": "$350 + $2.60 fees", "dte": "9 today, 7 on Dec 24", "close_cost": "mid 3.05 (-$155), natural...
- Against: PASS is on defined size, not safety: ANT is below both strikes. Three ping attempts exist on Dec 24; if all fail the next is Dec 28 at DTE 3, and checks.py still passes on the 24th. Early assignment (time value about 3.76/sh, so unlikely...
- Outcome: success (confidence 88; Met: the one open spread has max loss, DTE and exit rule; book PASS)
- Next time: Use the broker fill, not the TEST record, for max loss; check the live order status of each TEST order.
