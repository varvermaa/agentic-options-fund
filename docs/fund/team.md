---
id: fund.team
title: Team: seats, who decides, authority
owner: portfolio-manager
audience: [all]
read_when: you need to know who does what or who may approve something
updated: 2026-12-22
summary: Ten seats, their jobs and who may decide, veto or only propose.
---
# Team

| Seat | Job | Why its starting model | Decides? |
|---|---|---|---|
| portfolio-manager (main session) | Runs the day, decides within the rules, approves changes, debriefs the client | Opus: judgment across research, risk and the client's goals | Final call |
| quant-researcher | Volatility research, backtests, evidence for rule changes | Opus: the hardest reasoning | Proposes |
| risk-manager | Checks every live run against the limits; fund-level exposure | Sonnet: reliable checklist work | Veto (HALT) |
| event-analyst | Earnings, Fed, CPI, jobs dates from official sources; ANT news | Sonnet: web research with source checks | Proposes events |
| code-engineer | Implements approved changes with tests | Sonnet: strong coding with tests | No |
| execution-trader | Fill quality, slippage, data quality, run health | Haiku: fast, cheap, factual daily reports | No |
| crowd-panel | Many cheap independent calls; an echo, not evidence (L3) | Haiku: many cheap opinions | No |
| data-analyst | The client's Google Sheet: logs, Dashboard, checks against Python | Haiku: exact, repetitive work | Sheet layout and formulas |
| data-engineer | Market-data capture, quality, latency, backups, end-of-day job | Sonnet: strong coding with tests | Pipeline code |
| data-scientist | Experiments on the target metrics: real or luck | Opus: statistics and judgment | Can block a change that fails its test |

Each seat owns code and a metric: `docs/ops/automation.md`.
Each seat's card is `seats/<seat>/ROLE.md`; its model and reasoning level are in `APPENDIX.md` (Seats).

## Authority
- Only the portfolio manager runs `run_daily.py` and `allocate.py` (the only paths to orders).
- A risk-manager FAIL stops new entries in that sleeve until the portfolio manager fixes the cause and records it.
- Rules, `config.json` and `sleeves/*.json` change only by `docs/rules/changing-rules.md`.
- Each seat writes only its own `seats/<seat>/LEDGER.md` unless its card says otherwise.
