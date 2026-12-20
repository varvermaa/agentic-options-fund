---
id: rules.execution
title: Execution rules R14-R16
owner: portfolio-manager
audience: [portfolio-manager, execution-trader, code-engineer, risk-manager]
read_when: placing, checking or measuring orders and fills
updated: 2026-12-20
summary: Model fills, one decision a day, the multi-leg limit-order ladder on Alpaca paper.
---
# Execution rules

| ID | Rule |
|---|---|
| R14 | Model fills (tests, replays, shadow books): mid worsened by 25% of the bid-ask spread, plus $0.65 per contract per leg. |
| R15 | One trading decision per sleeve per day, only in the last 30 minutes before the close; no new entry on a day a trade closed. |
| R16 | One multi-leg limit order on Alpaca paper starting at the model price, stepped toward the natural price every 60 s (3 steps; exits may go 2 ticks past natural); cancel if unfilled. Unfilled entry = no trade; unfilled exit = retry next run. The ledger books Alpaca's actual fills. |

Each run checks the sleeve's ledger against Alpaca's option positions (`broker_check` in state.json).
Code: `antpaper/execute.py`, `antpaper/alpaca.py`, `antpaper/broker.py`.
