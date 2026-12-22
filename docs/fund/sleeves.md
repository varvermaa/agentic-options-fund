---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, quant-researcher]
read_when: checking capital, a sleeve's settings, or whether a sleeve should close
updated: 2026-12-22
---
# Sleeves ($100,000 paper)
| Sleeve | Capital | What | Settings | State |
|---|---|---|---|---|
| SPY | $70,000 | weekly SPY spreads, 6-10% of the sleeve at risk per trade | `config.json` + `sleeves/SPY.json` | `state/SPY/` |
| ANT | $5,000 | weekly ANT spreads | `config.json` | `state/` |
| Reserve | $25,000 | SGOV (0-3 month T-bills), never used for options | `allocate.py` | `state/reserve/` |
| Desk | shares fund equity | 30-45 DTE spreads, `docs/rules/desk.md` | `desk.json` | `state/desk/` |

WHY: SPY beat T-bills after tax in the backtest (`docs/research/backtests.md`). ANT has no option history to test and Claude's maker is the company, so it stays small.
WATCH: rolling 3-month after-tax return trails T-bills.
CLOSE: 6 months behind T-bills -> no new entries, capital to the reserve. All option sleeves closed -> the fund closes.
DRAWDOWN: fund 15% below $100,000 -> all sleeves HALT until the PM writes a lesson and a fix.
FUND RISK: open max losses under $15,000 and, by D5, under 10% of equity; `ops/checks.py` enforces the smaller.
