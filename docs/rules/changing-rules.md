---
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, code-engineer, risk-manager, data-scientist]
read_when: proposing, reviewing or making any change to rules, config or sleeves
updated: 2026-12-22
---
# Changing rules
WHEN: 5+ closed trades in that sleeve, or a clear bug, or a rule that can never trade (L05). Desk settings go through `docs/ops/experiments.md` instead.
1. quant-researcher proposes: rule id, old vs new, evidence (trades or replays with counts), expected effect, the test.
2. risk-manager reviews -> PM approves or rejects.
3. Lesson line in `docs/lessons.md` first -> code-engineer (or the code's owner) implements with a test.
4. Bump `rules_version` (`config.json` sleeves, `desk.json` desk): patch = wording, minor = parameters, major = new rule. New entries only. Update the rule's doc and the RULES list in `run_daily.py`.
5. `python3 -m pytest -q tests` and `python3 ops/docs.py build` both clean. Row in `docs/playbook/changelog.md`.
