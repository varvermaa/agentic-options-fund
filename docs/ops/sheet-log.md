---
id: ops.sheet-log
title: The Google Sheet trade log: tabs and rules
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, execution-trader]
read_when: writing to or reading the client's Google Sheet log
updated: 2026-12-20
summary: Sheet id, the six tabs, which columns are formulas, and what each run writes.
---
# Google Sheet log ("DUET_FIN trade log")

Spreadsheet id `1g5uiPmob7Sd2bCi6PYdf2kkAolEgbi0UH1DXwH1gVRU` (the client's own sheet; use only its tabs and columns).

| Tab | One row per | Formula (auto) columns: never write |
|---|---|---|
| Decisions | decision, including every Python or agent veto | Width (H), Credit % of width (W), Reward to risk (Z) |
| Orders & fills | order, entry or exit, test or real | Slippage (J) |
| Positions & exits | position: entry on open, exit cells filled on close | Fees (R), P&L (S), Reward (T) |
| Daily debrief | trading day | Day % (C), Since start % (D), Fund minus T-bills (F) |
| Rule changes | rule or approach change | none |
| Settings | setting | blue = input, black = formula |

Notes: T-bills since start is a fraction (0.0037 = 0.37%). Confidence is 0-1 (score / 100). Test orders have Test order = TRUE.
The desk rows are logged with Sleeve = Desk. Python queues rows (`state/desk/sheet_queue.jsonl`); the LLM flushes them.
