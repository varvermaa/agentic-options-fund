---
id: lessons.L07
title: L07: A secret only works with its own key
owner: portfolio-manager
audience: [portfolio-manager, code-engineer]
read_when: before changing an approach, or when something similar looks wrong
updated: 2026-12-20
summary: Regenerating Alpaca keys retires the old pair; every saved Secret must match the Key ID.
---
# L07 - 2026-12-20 - A secret only works with its own key
- Evidence: After keys were regenerated, the data API worked with the new pair while the trading API kept the old Secret and answered 401.
- Lesson: Every saved Secret and the Key ID file must come from the same pair.
- Action: One Key ID file; the docs say which host's Secret to re-save (`docs/ops/alpaca.md`).
