---
id: rules.entry
title: Entry rules R1-R8
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher, code-engineer]
read_when: deciding, checking or changing how a trade is opened
updated: 2026-12-20
summary: Risk gates, expiry and events, regime, trend, structure, strikes, credit floor, sizing.
---
# Entry rules (v1.3.0). Values: ANT (`config.json`) / SPY (`sleeves/SPY.json`)

| ID | Rule |
|---|---|
| R1 | Risk gates: max 1 open position per sleeve; stop below minimum equity (ANT $250, SPY $35,000); no new entry while the sleeve's HALT file exists. |
| R2 | Expiry nearest 7 days out, within 4-10 days. An event before expiry (`events` in the sleeve's settings): earnings block the trade; Fed, CPI or jobs days halve size. |
| R3 | Regime = 7-day at-the-money implied vol / 10-day realized vol. Sell premium at full size if >= 1.15 (SPY 1.10); buy premium if <= 0.85 (SPY 0.80); else sell at half size. |
| R4 | Trend = price vs its 10-day average: >= +3% up, <= -3% down, else flat. |
| R5 | Selling: up -> put credit spread; down -> call credit spread; flat -> iron condor. Buying: up -> call debit spread; down -> put debit spread; flat -> no trade. |
| R6 | Short strike by delta, long wing by width; both are levers chosen by R17 (ANT widths $2/3/5, SPY $5/10/15; deltas ANT 0.20-0.30, SPY 0.16-0.25). Every leg liquid: bid >= $0.05 and a tight bid-ask. |
| R7 | Credit after slippage >= 20% of width (condor 30%); debit <= 50% of width. |
| R8 | Size: max loss with commissions <= risk fraction x equity (ANT 50% full / 25% half; SPY 10% / 6%) and within cash. |

Every decision lists the rules that fired with their numbers, plus breakeven and reward-to-risk.
Code: `antpaper/strategy.py` (`decide_entry`). Learning that picks the levers: `docs/rules/learning.md`.
