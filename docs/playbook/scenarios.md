---
id: playbook.scenarios
title: Playbook: approaches by scenario
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, risk-manager]
read_when: choosing or reviewing which approach fits the current market scenario
updated: 2026-12-20
summary: Which structure and levers each scenario uses per sleeve, and the refinement rules.
---
# Playbook (kept by the portfolio manager; numbers live in `state/**/playbook.json`)

Scenario = regime (`sell` rich options / `neutral` / `buy` cheap options) x trend (`up` / `down` / `flat`).
Events sit on top: earnings block, Fed/CPI/jobs halve size.

| Scenario | SPY | ANT |
|---|---|---|
| sell + up | Put credit spread; levers learned ($5/10/15, 0.16-0.25 delta) | Put credit spread ($2/3/5, 0.20-0.30) |
| sell + down | Call credit spread | Call credit spread |
| sell + flat | Iron condor | Iron condor |
| neutral | As above at half size | As above at half size |
| buy + trend | Debit spread in the trend's direction | Same |
| buy + flat | No trade (cash earns T-bills) | No trade |

## Refinement
- Per scenario, settings move between preferred, probation and retired automatically (R17).
- Weekly (Fridays) the PM reviews each sleeve's `playbook.json` and records any decision in
  `docs/playbook/changelog.md` with the evidence.
- A whole sleeve's fate follows `docs/fund/sleeves.md`.
