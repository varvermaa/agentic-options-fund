---
id: rules.rationale
title: Why the rules are what they are
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher]
read_when: questioning whether a rule makes sense, or before proposing a change
updated: 2026-12-20
summary: The edge (variance risk premium), skew, no directional edge, never trusting mid fills.
---
# Why these rules (research of Dec 19-20, 2026)

- No directional edge: the options market and the calibrated model put ANT's 6-month odds of rising
  at 46-48%. So the fund earns option premium with capped loss instead of betting on direction.
- The edge: implied volatility has on average exceeded realized volatility in equity and index options
  (the variance risk premium). R3 stands aside from selling when recent realized vol is clearly higher.
- Skew: out-of-the-money puts trade at higher implied vol; a put credit spread buys that richer wing.
  Track whether call spreads do better.
- Direction comes from the trend filter, not opinions (the 25-agent crowd leaned bearish; L3).
- Fills assume we never get the mid price. If results only work at mid, they don't work.
- Index sleeve: weekly SPY put spreads beat T-bills after tax in 2024-2026 (`docs/research/backtests.md`).
