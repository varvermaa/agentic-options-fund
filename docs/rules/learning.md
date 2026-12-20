---
id: rules.learning
title: Learning rule R17: levers, scenarios, playbook
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, code-engineer]
read_when: you need to know how levers are chosen or how the fund learns from results
updated: 2026-12-20
summary: Thompson sampling over lever settings per market scenario, shadow books, retire/probation/preferred.
---
# R17: learning which levers work

- Levers: spread width x short delta (9 settings per sleeve). Hard limits and R1-R16 never learn.
- Scenario at entry = premium regime x trend, e.g. `sell|up`. Each trade is tagged with it.
- Reward of a closed trade = P&L / max loss at entry, clipped to [-1.5, 1.5]. Live fills weight 1;
  shadow books (every setting runs its own book on model fills each live day) weight 0.5.
- Belief per setting and scenario: normal mean, starting from the setting's all-scenario belief.
- Choice: Thompson sampling among settings the rules allow today, seeded by the date (replayable).
- Status per scenario: preferred (mean > 0, 5+ trades), probation, retired (mean + 1 sd < 0, 8+ trades).
  Retired settings are not traded in that scenario.
- Logs (append-only): `state/**/decisions.jsonl`, `state/**/rewards.jsonl`; learned table `state/**/playbook.json`.

Code: `antpaper/learner.py`; wiring in `run_daily.py` (`choose_arm`). Narrative playbook: `docs/playbook/scenarios.md`.
