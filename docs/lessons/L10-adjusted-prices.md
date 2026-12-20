---
id: lessons.L10
title: L10: Never mix adjusted stock prices with option prices
owner: portfolio-manager
audience: [quant-researcher, code-engineer]
read_when: before changing an approach, or when something similar looks wrong
updated: 2026-12-20
summary: Option strikes live in raw prices; a result far above the base rate is a bug until shown otherwise.
---
# L10 - 2026-12-20 - Never mix adjusted stock prices with option prices
- Evidence: Dividend-adjusted SPY closes (2-3% low in 2024) made an iron condor show +15%/month.
- Lesson: Use raw prices with options; distrust results above +5%/month.
- Action: Backtests use adjustment=raw.
