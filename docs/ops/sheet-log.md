---
owner: data-analyst
audience: [data-analyst, portfolio-manager, risk-manager, execution-trader]
read_when: writing to or reading the client's Google Sheet log
updated: 2026-12-22
---
# Google Sheet log
ID: `1g5uiPmob7Sd2bCi6PYdf2kkAolEgbi0UH1DXwH1gVRU` (the client's own sheet; data-analyst owns the layout)

| Tab | One row per | ! Never write (formulas) |
|---|---|---|
| Decisions | decision, including every veto | H width, W credit % of width, Z reward to risk |
| Orders & fills | order, entry or exit, test or real | J slippage |
| Positions & exits | position; exit cells filled on close | R fees, S P&L, T reward |
| Daily debrief | trading day | C day %, D since start %, F fund minus T-bills |
| Rule changes | rule or approach change | none |
| Dashboard | metric | everything except the blue inputs at the bottom |
| Strategy log | strategy, open or closed | none |
| Fund log | trading day: value, low, SPY, AI cost | G to J |
| Agent log | agent per day: sessions, API calls | none |
| Miss log | loss or open trade tagged avoidable | none |
| Rule log | desk trade: rules broken | none |
| Consistency log | one test answer | none |
| Settings | setting; blue = input, black = formula | the black cells |

WRITE: `python3 ops/sheet.py plan` -> `update_values` unchanged -> `python3 ops/sheet.py done`. Formula cells arrive as null = left alone. ! Never append.
UNITS: T-bills since start is a fraction (0.0037 = 0.37%). Confidence is 0-1 (score / 100). Test orders have Test order = TRUE. Desk rows have Sleeve = Desk.
