---
id: ops.desk-run
title: Desk run: cheap ping, wake reasons, candidate review, sheet log
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, event-analyst, quant-researcher, execution-trader, data-analyst, data-engineer]
read_when: a scheduled desk ping said WAKE, or you review a desk candidate or flush the sheet log
updated: 2026-12-22
summary: What to do for each wake reason: candidates, exit, alarm, debrief; the candidate review; the sheet sync; end of day.
---
# Desk run

The ping (`python3 run_desk.py ping`, hourly 10:35-15:35 ET on weekdays) costs no tokens when nothing needs a
decision: it prints `QUIET` (exit 0) and you end your turn. On `WAKE <reasons>` (exit 10):

| Reason | You do |
|---|---|
| CANDIDATES | Review below, then `python3 run_desk.py execute state/desk/decision.json`. |
| EXIT | An exit ran or failed on its own. Read the notes; an unfilled exit retries next ping. Nothing to approve. |
| TEST_EXIT | A TEST spread hit a D7 exit and the ping closed it (or tried). Tell the client; an unfilled close retries next ping. |
| GUARDRAIL | Once a day at the screen. Read `python3 ops/metrics.py report`, fix the cause, and name it in the debrief (`docs/ops/metrics.md`). |
| ALARM | Fix the cause first (unpaired leg, heat, drawdown, failed sleeve run, failed risk check). `python3 ops/checks.py` repeats the checks. |
| DEBRIEF | Relay the debrief lines the ping printed. |

## Review of a candidate (code has already done structure, size, sector and known dates)
1. If `look_up` is not empty: **event-analyst** finds the date on an official page and records it with `antpaper/events.py`. Not found = veto.
2. **event-analyst** also reads the news on the ticker and its sector: FDA, product, regulator, index change, contagion, odd momentum.
   Company events before expiry go into `events.json` as well (a veto).
3. You argue against the trade once: what gap would hurt it most? Then APPROVE or VETO. Default is cash.
Log the seat call: `python3 ops/metrics.py session event-analyst ok|fail <seconds> <note>`.
Write the decision JSON (`ticker, strategy, expiration, short_strike, long_strike, decision, confidence_score 0-100, binary_catalyst_detected,
sector, veto_reasons, concise_rationale`) to `state/desk/decision.json`. Trades deployed together share `strategy_id` and `strategy_name`.
`execute` checks dates, size and limits again and refuses anything unknown.

**Macro (the client's directive):** Fed, CPI and jobs dates do not veto a trade by themselves. No second spread within 2 days before one.

## Google Sheet (owner: data-analyst)
`python3 ops/sheet.py plan` prints exact ranges; pass each to `update_values` unchanged; then `python3 ops/sheet.py done`. Never use append.

## End of day
Ledger entry, and a lesson if something went wrong. Then `python3 ops/pipeline.py eod`: tests, docs, backup, raw-data archive, secret scan,
commit, push. Upload both `duet_fin_bundle_*` files of the day to artifact e92b84c5-0a18-4361-b898-9f42fa5f5e1d (`docs/ops/restore.md`).
