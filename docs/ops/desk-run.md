---
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, event-analyst, quant-researcher, execution-trader, data-analyst, data-engineer]
read_when: a desk ping said WAKE, a candidate needs review, a run failed, or it is end of day
updated: 2026-12-22
---
# Desk run
PING: `python3 run_desk.py ping`, hourly 10:35-15:35 ET on weekdays. Exit 0 `QUIET` -> end the turn. Exit 10 `WAKE <reasons>` -> table.
LAST PING before the close (15:35, or 12:35 on a 1 pm close) also runs: both weekly sleeves, reserve, risk checks, desk screen, guardrails, debrief. It takes over 2 minutes.
PROJECT MISSING -> `docs/ops/restore.md`.

| Reason | Do |
|---|---|
| CANDIDATES | review below -> `python3 run_desk.py execute state/desk/decision.json` |
| EXIT | ran or failed by itself; read the notes; unfilled retries next ping |
| TEST_EXIT | ping closed a TEST spread by D7, or tried; tell the client; unfilled retries |
| GUARDRAIL | `python3 ops/metrics.py report` -> fix the cause -> name it in the debrief |
| ALARM | fix first: unpaired leg, heat, drawdown, failed sleeve run, failed risk check (`python3 ops/checks.py` repeats them) |
| DEBRIEF | relay the lines the ping printed |

## Candidate review (code already did structure, size, sector, known dates)
1. PM asks event-analyst: each date in `look_up` from an official page, plus news on ticker and sector (FDA, product, regulator, index change, contagion, odd momentum).
2. PM records each date with `antpaper/events.py`. ! Date not found = veto. Company event before expiry = veto.
3. PM argues against once: which gap hurts most? -> APPROVE or VETO. Default is cash.
4. `state/desk/decision.json`: `ticker, strategy, expiration, short_strike, long_strike, decision, confidence_score 0-100, binary_catalyst_detected, sector, veto_reasons, concise_rationale`; trades deployed together share `strategy_id`, `strategy_name`.
5. `execute` re-checks dates, size and limits and refuses anything unknown.
MACRO (client's directive): Fed, CPI, jobs dates do not veto by themselves. No second spread within 2 days before one.

## Sheet
`python3 ops/sheet.py plan` -> each range to `update_values` unchanged -> `python3 ops/sheet.py done`. ! Never append.

## End of day
ledger entry (+ lesson if something went wrong, + standup) -> `python3 ops/pipeline.py eod` (tests, docs, backup, raw archive, secret scan, commit, push) -> upload both `duet_fin_bundle_*` files of the day to artifact e92b84c5-0a18-4361-b898-9f42fa5f5e1d.
FRIDAYS: playbook review (`docs/playbook/scenarios.md`).
DEBRIEF, once a day, at most 3 short plain lines, numbers from `python3 ops/fund_report.py`: 1 fund value, day, since start, benchmark. 2 what was done and why. 3 next step or risk.
