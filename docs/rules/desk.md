---
id: rules.desk
title: Desk v2 rules D1-D8 (30-45 DTE VRP credit spreads)
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, risk-manager, event-analyst, code-engineer]
read_when: reviewing a desk candidate, checking a desk guardrail, or changing desk.json
updated: 2026-12-22
summary: Screen for IV30 minus RV30 of 3+ points, credit spreads only, earned per-trade risk (cap 10%), 10% total heat, one per sector, automatic exits.
---
# Desk v2 (rules 2.2.0, `desk.json`, `antpaper/vrp.py`)

Added beside the weekly sleeves on 2026-12-20 from the client's desk directive. It harvests the variance risk
premium (VRP) with defined-risk credit spreads. **Default is NO TRADE.** Universe (17): SPY, QQQ, IWM, ANT, NVDA, AMD, SPCX, AAPL, MSFT, TSLA, AMZN, plus health care XLV, IBB, XBI, LLY, UNH, JNJ (`desk.json`; sector from the list, one open position per sector, so only one Information Technology and one Health Care name at a time).

| ID | Rule (enforced by Python; no agent can override) |
|---|---|
| D1 | VRP gate: 30-day ATM implied vol minus 30-day realized vol >= 3 vol points; no IV or RV (ANT's first 30 days) = no trade. |
| D2 | Structure by trend (price vs 20/50-day averages): up = bull put spread, down = bear call spread, mixed = no trade. The short strike sits beyond the 20-day low (puts) or high (calls). |
| D3 | Contract: 30-45 DTE, short leg 0.15-0.25 delta nearest 0.20, long leg one width away; every leg bid >= $0.05 and bid-ask within $0.15 or 15% of mid. |
| D4 | Credit after 25% slippage >= 15% of width; size so max loss (with fees) <= the **earned** risk cap (below), never above the 10% ceiling. |
| D5 | Portfolio heat: all open max losses (desk, sleeves, tests) <= 10% of equity. |
| D6 | One open position per sector and per ticker. |
| D7 | Exits run automatically in the ping: 50% of credit kept, loss of 1.75x credit, or 7 DTE. Unfilled exits retry each ping. |
| D8 | Veto: a company event before expiry or an unconfirmed earnings date (`antpaper/events.py`); a second spread within 2 days before a Fed, CPI or jobs date; bad news in the review (`docs/ops/desk-run.md`). |

Alarms that wake the LLM: a leg without its cover, heat over the cap, equity 15% below $100,000 (creates the
desk HALT file), a failed exit. A decision is a JSON object (schema in `antpaper/vrp.py`); the gate only accepts
a candidate Python screened. Logged to the Google Sheet (Decisions, Orders & fills, Positions & exits).

## Earned sizing (client rule, 2026-12-20): bigger bets only after proven wins in the same scenario
Scenario = structure + trend (e.g. `BULL_PUT_SPREAD|up`). Every scenario starts in **probation at 0.5% of equity** per trade.
It moves up only on its own closed desk trades (`state/desk/closed.jsonl`, net of fees): 3 trades = 2%, 6 = 4%,
9 = 6%, 12 = 8%, 15 = 10%, each needing a win rate >= 70% and profit factor >= 1.5. Three straight losses, or a negative sum over the last 5,
drops it one tier. The client raised the ceiling from 2% to 10% on 2026-12-20; any further rise needs their explicit word. At a 10% tier one trade can use all of the 10% portfolio heat (D5), so only one such spread fits at a time. Code: `vrp.earned_risk_frac`.
The weekly sleeves keep their own sizing and learner (R8, R17) for now.
**Review date 2027-01-21 (client instruction, 2026-12-20):** after one month of live trading, the portfolio manager reviews the team's
record (trades closed, win rate, return vs T-bills and the S&P 500, any L13-type mistakes). If it is proven, the client may extend the
ladder from 15 to 40 trades per top tier. Until then the ladder stays as above; no seat may change it.
