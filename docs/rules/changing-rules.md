---
id: rules.changing
title: How rules and settings change
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, code-engineer, risk-manager]
read_when: proposing, reviewing or making any change to rules, config or sleeves
updated: 2026-12-20
summary: Evidence first (5+ closed trades or a bug), lesson, version bump, test, approval path.
---
# Changing rules

1. Only after 5+ closed trades in that sleeve, for a clear bug, or for a rule that can never trade (L5).
2. The quant researcher writes the proposal: rule ID, old vs new, evidence (trades or replays with counts),
   expected effect, the test. The risk manager reviews it. The portfolio manager approves or rejects.
3. Record a lesson first (`docs/lessons/TEMPLATE.md`), then the code engineer implements it with a test.
4. Bump `rules_version` in `config.json`: patch = wording, minor = parameters, major = a new rule.
   New rules apply to new entries only. Update the rule's doc in `docs/rules/` and the RULES list in `run_daily.py`.
5. All tests pass (`python3 -m pytest -q tests`) and `python3 ops/docs.py build` reports no problems.
