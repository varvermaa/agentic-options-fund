---
owner: portfolio-manager
audience: [portfolio-manager, code-engineer]
read_when: writing or editing any doc, or changing how seats talk
updated: 2026-12-22
---
# Doc and message format
HEADER: owner, audience, read_when, updated (optional max_lines, pinned). LIMITS: doc 100 lines, card 60, ledger 150.
ONE HOME PER FACT: point to the owner file, do not copy. Reading a doc outside your map 3 times in 30 days adds it to your map.
AFTER ANY DOC CHANGE: `python3 ops/docs.py build` (must report 0 problems). README.md is for people; every other doc is for agents.
STYLE: fact per line, `KEY: value`, tables only for real grids, exact paths and commands, no history or reasons in tier 1.

## Why this shape (sources read as search summaries, 2026-12-22)
Recall falls as context grows -> small task file, no history (anthropic.com/engineering/effective-context-engineering-for-ai-agents).
Vague briefs made subagents duplicate work -> goal, limits, answer fields (anthropic.com/engineering/multi-agent-research-system).
Models did 39% worse when instructions arrived over many turns -> one full brief, 2 follow-ups at most (arXiv 2505.06120).
Strict formats hurt reasoning -> reason first, format last (arXiv 2408.02442).
Agent teams fail on design, misalignment and weak verification -> fixed roles, `check`, code-verified sources (arXiv 2503.13657).
