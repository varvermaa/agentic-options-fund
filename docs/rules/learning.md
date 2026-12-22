---
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, code-engineer, data-scientist]
read_when: you need to know how sleeve levers are chosen or how the fund learns from results
updated: 2026-12-22
---
# R17: learning which levers work (weekly sleeves)
LEVERS: spread width x short delta, 9 settings per sleeve. ! Hard limits and R1-R16 never learn.
SCENARIO at entry = premium regime x trend, e.g. `sell|up`; each trade is tagged with it.
REWARD = P&L / max loss at entry, clipped to [-1.5, 1.5]. Weight: live fill 1, shadow book 0.5 (every setting runs its own book on model fills each live day).
BELIEF per setting and scenario: normal mean, starting from the setting's all-scenario belief.
CHOICE: Thompson sampling among settings the rules allow today, seeded by the date (replayable).
STATUS per scenario: preferred (mean > 0, 5+ trades), probation, retired (mean + 1 sd < 0, 8+ trades; not traded there).
LOGS (append-only): `state/**/decisions.jsonl`, `state/**/rewards.jsonl`; table `state/**/playbook.json`.
CODE: `antpaper/learner.py`, `run_daily.py` `choose_arm`. NARRATIVE: `docs/playbook/scenarios.md`.
