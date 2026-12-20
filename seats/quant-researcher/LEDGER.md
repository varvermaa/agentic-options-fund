---
id: seats.quant-researcher.ledger
title: Quant researcher ledger
owner: quant-researcher
audience: [quant-researcher, portfolio-manager]
read_when: you are the quant-researcher (last 3 entries are tier 1), or the portfolio manager writes a standup or sprint review
updated: 2026-12-20
summary: Every task the quant-researcher did: files read, steps, outcome, next time. Newest last.
---
# Quant researcher ledger (newest last; old entries move to `seats/quant-researcher/archive/` automatically)

### 2026-12-20 - Ledger opened
- Scenario: n/a
- Files read: none
- Steps: ledger created by the portfolio manager (moved from ledgers/quant-researcher.md into this seat folder).
- Outcome: n/a
- Next time: follow the current approach in seats/quant-researcher/ROLE.md.

### 2026-12-20 - Propose two client test trades (ANT rules pick, SPY backtest variant), no orders
- Scenario: ANT neutral|up (IV/RV 1.14, +22.5% vs 10d avg); SPY no-trade (cheap options, flat trend)
- Files read: out/decision.json, docs/research/backtests.md, state/raw/20261219-2331_snap.json.gz, state/SPY/raw/20261219-2331_snap.json.gz, docs/rules/entry.md (R2 line only)
- Steps: read the preview's legs (R6) and expiry (R2); found the task's 2026-12-28 ANT expiry does not exist (snap has 12-24, 12-31; rules picked 12-31, 10 DTE from Mon), used 12-31; priced both legs from Friday 16:45 quotes; picked SPY 12-28 715P (delta 0.19) / 700P ($15, 2.1%) over 714/699 (more credit, round strikes); limit = net mid - 25% of combined bid-ask, rounded down to the cent.
- Outcome: pending (ANT 143/138P @1.07 cr, SPY 715/700P @1.09 cr; judged at expiry 12-31 / 12-28 vs max loss $393 / $1,391)
- Next time: check the expiry against the snapshot before pricing; SPY credit is 7% of width, far under R7's 20% floor, so say it is a strategy test only.
