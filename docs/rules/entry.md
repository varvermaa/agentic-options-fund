---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, code-engineer]
read_when: deciding, checking or changing how a weekly sleeve trade is opened
updated: 2026-12-22
---
# Entry rules, weekly sleeves (v1.3.0). Values: ANT (`config.json`) / SPY (`sleeves/SPY.json`)
R1 GATES: 1 open position per sleeve; stop below minimum equity (ANT $250 / SPY $35,000); no entry while the HALT file exists.
R2 EXPIRY: nearest 7 days out, within 4-10. Event before expiry (`events` in settings): earnings block; Fed, CPI, jobs halve size.
R3 REGIME = 7-day ATM implied vol / 10-day realized vol. >= 1.15 (SPY 1.10) sell premium, full size. <= 0.85 (SPY 0.80) buy premium. Between: sell at half size.
R4 TREND = price vs its 10-day average: >= +3% up, <= -3% down, else flat.
R5 STRUCTURE: sell: up -> put credit spread, down -> call credit spread, flat -> iron condor. Buy: up -> call debit spread, down -> put debit spread, flat -> no trade.
R6 STRIKES: short by delta, long by width, both chosen by R17 (widths ANT $2/3/5, SPY $5/10/15; deltas ANT 0.20-0.30, SPY 0.16-0.25). Every leg bid >= $0.05 with a tight bid-ask.
R7 PRICE: credit after slippage >= 20% of width (condor 30%); debit <= 50% of width.
R8 SIZE: max loss with commissions <= risk fraction x sleeve equity (ANT 50% full, 25% half / SPY 10%, 6%) and within cash.
OUTPUT: every decision lists the rules that fired with numbers, breakeven, reward-to-risk. CODE: `antpaper/strategy.py` `decide_entry`. LEVERS: `docs/rules/learning.md`.
