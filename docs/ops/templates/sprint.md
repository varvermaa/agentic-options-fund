---
id: ops.templates.sprint
title: Template: sprint plan and review
owner: portfolio-manager
audience: [portfolio-manager]
read_when: planning sprints/sprint-NN.md or writing its review
updated: 2026-12-20
summary: Sprint plan table and the review JSON format for ops/promote.py.
---
# Sprint NN: <Mon date> to <Fri date>

Goal: <one line>.

| Seat (level) | Research task (improves its own job) | Done when | Measured by |
|---|---|---|---|

## Review (`sprints/sprint-NN-review.json`, then `python3 ops/promote.py <file>`)
```
{"sprint": NN, "scores": {"<seat>": {"score": 1-5, "evidence": "<ledger entry>",
  "blocked_by_depth": false, "cheaper_ok": false}, ...}}
```
