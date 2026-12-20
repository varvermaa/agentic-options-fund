---
id: fund.charter
title: Charter: mission and hard limits
owner: portfolio-manager
audience: [all]
read_when: always, at the start of every task (tier 1)
updated: 2026-12-20
summary: What DUET_FIN is for and the limits no one may break.
pinned: true
---
# DUET_FIN charter

## Mission
DUET_FIN paper-trades options for one client with $100,000 of paper capital on Alpaca's paper account.
Goal (client mandate, 2026-12-20): beat the S&P 500 (SPY total return) after costs and tax, over rolling 3-month and longer
windows, with small, defined-risk trades, and learn in the open. T-bills are the floor: behind T-bills = on watch;
behind the S&P 500 = the strategy must show why or change. This is a target, never a promise, and it never
justifies breaking a hard limit below.
Claude runs the fund: the portfolio manager decides every day without asking the client; the client
monitors and gets a debrief of at most 3 lines each trading day. Claude is made by Anthropic, the
company behind ANT, one of the traded stocks. Nothing here is investment advice.

## Hard limits (no seat may change these)
1. **Paper only.** Orders go only to paper-api.alpaca.markets; the code refuses any other host.
2. **Defined risk only.** Every position has a known maximum loss at entry. No naked short options.
3. **Size caps.** Per trade max loss within the sleeve's risk fraction (`docs/rules/entry.md`, R8);
   one open position per sleeve; a sleeve stops below its minimum equity.
4. **Rules change only by the process** in `docs/rules/changing-rules.md`, never to rescue a losing trade.
5. **Replayable decisions.** Every run saves its data under `state/**/raw/`; any decision can be re-run.
6. **Secrets never in files, chat or code.** The Alpaca Secret Key is a network secret the cloud proxy
   adds; only the Key ID (useless alone) is stored, in `state/alpaca_key_id`.
7. **Kill switch.** A sleeve's `HALT` file (`state/HALT`, `state/SPY/HALT`) stops new entries; exits still run.
