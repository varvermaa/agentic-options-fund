---
id: seats.risk-manager.ledger
title: Risk manager ledger
owner: risk-manager
audience: [risk-manager, portfolio-manager]
read_when: you are the risk-manager (last 3 entries are tier 1), or the portfolio manager writes a standup or sprint review
updated: 2026-12-20
summary: Every task the risk-manager did: files read, steps, outcome, next time. Newest last.
---
# Risk manager ledger (newest last; old entries move to `seats/risk-manager/archive/` automatically)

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
