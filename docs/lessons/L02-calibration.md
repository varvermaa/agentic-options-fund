---
id: lessons.L02
title: L02: Calibrate with closed forms
owner: portfolio-manager
audience: [quant-researcher]
read_when: before changing an approach, or when something similar looks wrong
updated: 2026-12-20
summary: Noisy objectives make naive solvers diverge; prefer closed forms.
---
# L02 - 2026-12-20 - Calibrate with closed forms
- Evidence: An undamped Newton fit on simulated prices overshot (jump mean -163%); a damped fit with common random numbers converged in 2 rounds.
- Lesson: Noisy objectives make naive solvers diverge.
- Action: `antpaper/pricing.py` uses closed-form Black-Scholes and bisection only.
