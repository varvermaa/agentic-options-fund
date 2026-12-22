---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, code-engineer, execution-trader]
read_when: deciding or checking whether an open weekly sleeve position should close
updated: 2026-12-22
---
# Exit rules, weekly sleeves (checked in this order every live run). Desk exits: D7 in `docs/rules/desk.md`
R9 EXPIRY: never hold into expiry; close at expiry-day quotes. A missed expiry settles at intrinsic value.
R10 STOP: credit trade when closing costs >= 2x the credit; debit trade when worth 50% less than paid.
R11 PROFIT: credit trade once 50% of the credit is kept; debit trade at +60%.
R12 LAST DAY: <= 1 day left and a short strike within 3% of the price or in the money -> close.
R13 HOLD otherwise; mark at mid.
A day with a close has no new entry (R15). Orders follow R16. CODE: `antpaper/strategy.py` `decide_exit`.
