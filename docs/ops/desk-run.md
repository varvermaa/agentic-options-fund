---
id: ops.desk-run
title: Desk run: cheap ping, wake reasons, three-role review, sheet log
owner: portfolio-manager
audience: [portfolio-manager, risk-manager, event-analyst, quant-researcher, execution-trader]
read_when: a scheduled desk ping said WAKE, or you review a desk candidate or flush the sheet log
updated: 2026-12-20
summary: What to do for each wake reason: candidates, exit, alarm, debrief; the review prompts; flushing the queue to the Google Sheet.
---
# Desk run

The ping (`python3 run_desk.py ping`, hourly 10:35-15:35 ET on weekdays) costs no tokens when nothing needs a
decision: it prints `QUIET` (exit 0) and you end your turn. On `WAKE <reasons>` (exit 10):

| Reason | You do |
|---|---|
| CANDIDATES | Three-role review below, then `python3 run_desk.py execute state/desk/decision.json`. |
| EXIT | An exit ran or failed on its own. Read the notes; an unfilled exit retries next ping. Nothing to approve. |
| TEST_EXIT | A TEST spread hit a D7 exit (alert only). Close it: `python3 ops/test_trade.py close <client_order_id>`, log it, tell the client. |
| GUARDRAIL | Once a day at the screen. Read `python3 ops/metrics.py report`, fix the cause, and name it in the debrief (`docs/ops/metrics.md`). |
| ALARM | Fix the cause first (unpaired leg, heat, drawdown, failed sleeve run). Ask risk-manager if unsure. |
| DEBRIEF | Relay the debrief lines the ping printed. |

## Three-role review (only for candidates; one call per role, compact inputs)
Use `Agent` with the seat's `subagent_type` if it exists, else `general-purpose` told to run `python3 ops/docs.py boot <seat>`.
1. **event-analyst (catalyst dossier):** earnings, FDA, product keynotes, FOMC/CPI/PPI/NFP, news, sector contagion before the expiry.
2. **quant-researcher (structure auditor):** strikes vs the 20-day low/high, trend, bid-ask and credit vs expected value.
3. **risk-manager (skeptical CRO):** tail-gap risks; mandatory veto for any binary event before expiry, macro clustering, same-sector overlap.
After each seat call log it: `python3 ops/metrics.py session <seat> ok|fail <seconds> <note>` (fail = error, timeout or no usable JSON).
Each ends with the JSON decision (`ticker, strategy, expiration, short_strike, long_strike, decision, confidence_score 0-100,
binary_catalyst_detected, sector, veto_reasons, concise_rationale`). You approve only if all three approve; write the merged
JSON to `state/desk/decision.json`. Trades deployed together share a `strategy_id` and `strategy_name` in that JSON (`docs/ops/metrics.md`). If any official source cannot be opened, treat that event as unconfirmed and veto.

## Flush the Google Sheet log (log sheet id in `docs/ops/sheet-log.md`)
`python3 run_desk.py queue` prints `{"appends": {tab: [rows]}, "updates": [...]}`. For each tab use `append_values`
(range `'<tab>'!A1`) with its rows; for each update find the row whose column `match_col` equals `match`, then
`update_values` the listed cells. Never write into (auto) columns. Then `python3 run_desk.py queue-clear`.

## End of day
`python3 ops/docs.py rotate && python3 ops/docs.py build`; ledger entry; a lesson if anything went wrong or was learned;
then push learnings: `git add -A && git commit -m "Learnings <date>" && git push origin main` (state/ and keys are git-ignored).
