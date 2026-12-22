---
owner: portfolio-manager
audience: [portfolio-manager, execution-trader, code-engineer, risk-manager]
read_when: placing, checking or measuring orders and fills
updated: 2026-12-22
---
# Execution rules
R14 MODEL FILL (tests, replays, shadow books): mid worsened by 25% of the bid-ask spread, plus $0.65 per contract per leg.
R15 ONE decision per sleeve per day, only in the last 30 minutes before the close; no new entry on a day a trade closed.
R16 LADDER: one multi-leg limit order at the model price, stepped toward the natural price every 60 s (3 steps; exits may go 2 ticks past natural), cancelled if unfilled. Unfilled entry = no trade. Unfilled exit = retry next run. The ledger books Alpaca's actual fills.
RECONCILE: each run compares the sleeve with Alpaca's option positions (`broker_check` in state.json).
CODE: `antpaper/execute.py`, `antpaper/alpaca.py`, `antpaper/broker.py`.
