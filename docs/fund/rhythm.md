---
owner: portfolio-manager
audience: [portfolio-manager]
read_when: planning or reviewing a sprint, writing a standup, or applying the ladder
updated: 2026-12-22
---
# Rhythm
STANDUP: after the 3:35 pm run. `meetings/<date>.md` + `.json` (same shape as the latest one). Fund: equity, day %, since start vs S&P and T-bills; per sleeve action, rule ids. Seats: done, next, blocker. Decisions: what, why, who, when.
SPRINT: 7 days. Plan Monday, one task per seat that improves its own job. Delegate Monday to Wednesday. Review on the last trading day.
PLAN FILE: `sprints/sprint-<NN>.md`: goal line, then rows `seat (level) | task | done when | measured by`.
REVIEW FILE: `sprints/sprint-<NN>-review.json` -> `python3 ops/promote.py <file>`
```
{"sprint": NN, "scores": {"<seat>": {"score": 1-5, "evidence": "<ledger entry>", "blocked_by_depth": false, "cheaper_ok": false}}}
```
CONSISTENCY TEST: at each review, `docs/ops/consistency-cases.md`.

## Capability ladder (allocation, not motivation)
RUNGS: haiku low..max, sonnet low..max, opus low..max. ! Fable only with the client's approval.
UP one: score 4+ and above the sprint median two sprints running, or blocked by depth.
DOWN one: score 2 or less twice, or `cheaper_ok`.
STATE: `ops/scorecard.json`; `ops/promote.py` writes model and effort into `.claude/agents/<seat>.md`.
