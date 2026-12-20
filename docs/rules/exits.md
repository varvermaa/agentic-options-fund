---
id: rules.exits
title: Exit rules R9-R13
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, code-engineer, execution-trader]
read_when: deciding or checking whether an open position should close
updated: 2026-12-20
summary: Expiry day, stop at 2x credit, take profit at 50%, last-day risk, else hold.
---
# Exit rules (checked in this order every live run)

| ID | Rule |
|---|---|
| R9 | Never hold into expiry: close at expiry-day quotes. A missed expiry settles at intrinsic value. |
| R10 | Stop: a credit trade closes when closing costs >= 2x the credit; a debit trade when worth 50% less than paid. |
| R11 | Take profit: a credit trade closes once 50% of the credit is kept; a debit trade at +60%. |
| R12 | With <= 1 day left, close if a short strike is within 3% of the price or in the money. |
| R13 | Otherwise hold; mark at mid prices. |

On a day a trade closes, no new entry opens (R15). Closing orders follow R16 (`docs/rules/execution.md`).
Code: `antpaper/strategy.py` (`decide_exit`).
