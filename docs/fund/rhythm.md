---
id: fund.rhythm
title: Rhythm: standups, 7-day sprints, capability ladder
owner: portfolio-manager
audience: [portfolio-manager]
read_when: planning or reviewing a sprint, writing a standup, or applying the ladder
updated: 2026-12-20
summary: Daily standup, weekly sprint plan and review, and how seats move up or down a model or effort level.
---
# Rhythm

## Daily standup (after the 3:40 pm run)
The portfolio manager reads each seat's latest ledger entries and writes `meetings/<date>.md`
from `docs/ops/templates/standup.md`: fund result, each seat's done / next / blocker, decisions.

## Sprints (7 days)
- Plan at Monday's 12:40 pm run: `sprints/sprint-<NN>.md` from `docs/ops/templates/sprint.md`, one research
  task per seat on improving its own job, each with done-criteria and a measure.
- Work: at the 12:40 pm runs Monday to Wednesday the PM delegates each open task to its seat (one call each).
- Review on the last trading day after the 3:40 pm run: score each seat 1-5 with evidence from its ledger,
  save `sprints/sprint-NN-review.json`, run `python3 ops/promote.py sprints/sprint-NN-review.json`.

## Capability ladder (an allocation rule, not motivation)
Models do not want promotions or remember being scored. The ladder puts more capability where it pays.
Rungs: haiku low..max, sonnet low..max, opus low..max; Fable only with the client's approval.
- Up one rung: score 4+ and above the sprint median two sprints running (or blocked by depth).
- Down one rung: score 2 or less twice, or easy work a cheaper rung handles (`cheaper_ok`).
- Levels live in `ops/scorecard.json`; `ops/promote.py` writes `model` and `effort` into `.claude/agents/<seat>.md`.
