---
id: ops.sheet-log
title: The Google Sheet trade log: tabs and rules
owner: data-analyst
audience: [data-analyst, portfolio-manager, risk-manager, execution-trader]
read_when: writing to or reading the client's Google Sheet log
updated: 2026-12-22
summary: Sheet id, its tabs, which columns are formulas, and what each run writes.
---
# Google Sheet log ("DUET_FIN trade log")

Spreadsheet id `1g5uiPmob7Sd2bCi6PYdf2kkAolEgbi0UH1DXwH1gVRU` (the client's own sheet; the data-analyst owns the layout).

| Tab | One row per | Formula (auto) columns: never write |
|---|---|---|
| Decisions | decision, including every Python or agent veto | Width (H), Credit % of width (W), Reward to risk (Z) |
| Orders & fills | order, entry or exit, test or real | Slippage (J) |
| Positions & exits | position: entry on open, exit cells filled on close | Fees (R), P&L (S), Reward (T) |
| Daily debrief | trading day | Day % (C), Since start % (D), Fund minus T-bills (F) |
| Rule changes | rule or approach change | none |
| Dashboard | metric; formulas only, blue inputs at the bottom | everything except the blue inputs |
| Strategy log | strategy, open or closed | none |
| Fund log | trading day: value, low, SPY, AI cost | G to J |
| Agent log | agent per day: sessions and API calls | none |
| Miss log | loss or open trade tagged as avoidable | none |
| Rule log | desk trade: rules broken | none |
| Consistency log | one test answer | none |
| Settings | setting | blue = input, black = formula |

Notes: T-bills since start is a fraction (0.0037 = 0.37%). Confidence is 0-1 (score / 100). Test orders have Test order = TRUE.
The desk rows are logged with Sleeve = Desk. `ops/sheet.py` turns queued rows and
the metric logs into exact ranges; the connector only receives them. Auto columns are written as null, which leaves them alone.
