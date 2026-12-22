---
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, risk-manager, event-analyst, code-engineer, data-scientist]
read_when: reviewing a desk candidate, checking a desk guardrail, or changing desk.json
updated: 2026-12-22
---
# Desk v2 (rules 2.2.0; `desk.json`, `antpaper/vrp.py`)
IDEA: harvest the variance risk premium (implied vol above realized) with defined-risk credit spreads. ! Default is NO TRADE.
UNIVERSE (17): SPY, QQQ, IWM, ANT, NVDA, AMD, SPCX, AAPL, MSFT, TSLA, AMZN, XLV, IBB, XBI, LLY, UNH, JNJ. Sectors in `desk.json`.

Enforced by Python; no agent can override:
D1 VRP: 30-day ATM implied vol minus 30-day realized vol >= 3 points. No IV or RV (ANT's first 30 days) = no trade.
D2 STRUCTURE: price vs 20/50-day averages. Up -> bull put spread. Down -> bear call spread. Mixed -> no trade. Short strike beyond the 20-day low (puts) or high (calls).
D3 CONTRACT: 30-45 DTE; short leg 0.15-0.25 delta, nearest 0.20; long leg one width away; every leg bid >= $0.05 and bid-ask within $0.15 or 15% of mid.
D4 CREDIT AND SIZE: credit after 25% slippage >= 15% of width; max loss with fees <= the earned cap below, never above 10% of equity.
D5 HEAT: all open max losses (desk, sleeves, tests) <= 10% of equity.
D6 ONE open position per sector and per ticker.
D7 EXITS, automatic in the ping: 50% of credit kept, or loss of 1.75x credit, or 7 DTE. Unfilled retries each ping.
D8 VETO: company event before expiry; unconfirmed earnings date; second spread within 2 days before a Fed, CPI or jobs date; bad news in the review.

ALARMS: leg without its cover; heat over the cap; equity 15% below $100,000 (writes `state/desk/HALT`); failed exit; failed risk check.
GATE: accepts only a candidate Python screened, as a decision JSON (`docs/ops/desk-run.md`).

## Earned sizing (client rule, 2026-12-20): bigger only after proven wins in the same scenario
SCENARIO: structure + trend, e.g. `BULL_PUT_SPREAD|up`. Counts only its own closed desk trades, net of fees (`state/desk/closed.jsonl`).
TIERS (closed trades -> share of equity per trade): 0 -> 0.5% (probation), 3 -> 2%, 6 -> 4%, 9 -> 6%, 12 -> 8%, 15 -> 10%.
UP needs win rate >= 70% and profit factor >= 1.5. DOWN one tier: three straight losses, or a negative sum over the last 5.
At 10% one trade can use all of D5. Code: `vrp.earned_risk_frac`. Weekly sleeves keep R8 and R17.
! Raising the 10% ceiling or changing the ladder needs the client's explicit word.
[OPEN] 2027-01-21: PM reviews a month of live record (trades, win rate, return vs T-bills and S&P 500, L13-type mistakes). If proven, the client may extend the ladder from 15 to 40 trades.
