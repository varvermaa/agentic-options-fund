---
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, risk-manager]
read_when: choosing or reviewing which approach fits the current market scenario (weekly sleeves)
updated: 2026-12-22
---
# Playbook, weekly sleeves (numbers live in `state/**/playbook.json`)
SCENARIO = regime (`sell` rich options, `neutral`, `buy` cheap options) x trend (`up`, `down`, `flat`). Events on top: earnings block; Fed, CPI, jobs halve size.
sell+up -> put credit spread (SPY $5/10/15 wide, 0.16-0.25 delta; ANT $2/3/5, 0.20-0.30; levers learned by R17)
sell+down -> call credit spread | sell+flat -> iron condor | neutral -> the same at half size
buy+up or buy+down -> debit spread in the trend's direction | buy+flat -> no trade, cash earns T-bills
REFINE: settings move between preferred, probation and retired automatically (R17). Fridays the PM reviews each `playbook.json` and logs any decision with evidence in `docs/playbook/changelog.md`. A sleeve's fate: `docs/fund/sleeves.md`.
