---
id: ops.daily
title: Daily run procedure (the scheduled task follows this)
owner: portfolio-manager
audience: [portfolio-manager, execution-trader, risk-manager]
read_when: running, checking or debugging the daily run, or writing the client debrief
updated: 2026-12-20
summary: Step-by-step 12:40 and 3:40 pm runs: tests, sleeves, reviews, sprints, docs, backup, 3-line debrief.
---
# Daily run (weekdays 12:40 pm and 3:40 pm ET, scheduled)

Trades happen only in the last 30 minutes before the close: 12:40 acts on early-close days, 3:40 otherwise.
Make every decision yourself; the client monitors and does not approve trades.

1. Restore if `/home/user/ant-paper` is missing: `docs/ops/restore.md`.
2. `cd /home/user/ant-paper && python3 -m pytest -q tests` (stop and debrief if any fail).
3. `python3 run_daily.py --sleeve ANT`, `python3 run_daily.py --sleeve SPY`, `python3 allocate.py`.
4. If any sleeve ran live: risk-manager (every sleeve and fund exposure) and execution-trader (fills).
   A risk FAIL: create that sleeve's HALT file and say why.
5. Sprint steps from `docs/fund/rhythm.md` (Monday plan, Mon-Wed delegate, last trading day review + ladder).
6. After 3:40: standup `meetings/<date>.md`; your ledger entry; a lesson if a trade closed
   (`docs/lessons/TEMPLATE.md`); Fridays: playbook review (`docs/playbook/scenarios.md`).
7. `python3 ops/docs.py rotate && python3 ops/docs.py build`; fix any problem it lists.
8. `python3 pack.py duet_fin_bundle_<date>.json`; upload it to artifact e92b84c5-0a18-4361-b898-9f42fa5f5e1d.
9. Debrief the client once a day after the 3:40 run (at 12:40 only if something traded or broke).
   `python3 ops/fund_report.py` prints the numbers. At most 3 short lines:
   - Fund $X, today +a%, since start +b% (T-bills +c%).
   - What I did per sleeve, in a few words, with rule IDs.
   - Next step or risk flag.
