---
owner: portfolio-manager
audience: [all]
read_when: you need to know who does what, who may approve something, or whom to @ask
updated: 2026-12-22
---
# Team
| Seat | Job | Power | Ask it for |
|---|---|---|---|
| portfolio-manager | runs the day, final call within the rules, debriefs the client | decides | approvals, client wishes |
| quant-researcher | volatility research, backtests, strategy code | proposes | why a rule or structure should work |
| risk-manager | limits, fund exposure, daily checks | veto: FAIL stops new entries | whether something breaks a limit |
| event-analyst | dates from official sources, news | proposes; unknown date = veto | earnings, Fed, CPI, jobs, news |
| code-engineer | approved changes with tests, run scripts | none | feasibility, bugs |
| execution-trader | fills, slippage, price ladder | none | what an order really cost |
| data-analyst | client's Google Sheet | sheet layout and formulas | a number in the sheet |
| data-engineer | data capture, quality, latency, backups | pipeline code | whether data is complete and fresh |
| data-scientist | experiments on target metrics | can block a change that fails its test | real or luck, sample size |
| crowd-panel | many cheap independent calls | none; an echo, not evidence (L03) | nothing that needs evidence |

! Only the PM runs `run_desk.py execute`, `run_daily.py` live and `allocate.py`.
! A seat edits only code it owns (`docs/ops/automation.md`), with a test and PM approval.
LEVELS: model and effort per seat in `ops/scorecard.json`.
