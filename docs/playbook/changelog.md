---
owner: portfolio-manager
audience: [portfolio-manager, quant-researcher, data-scientist]
read_when: you need the history of rule, playbook and allocation decisions
updated: 2026-12-22
---
# Change log: `date | change | why` (append at the end)
2026-12-20 | ANT sleeve opened with rules v1.0-1.3 | Calibrated ANT model; preview runs
2026-12-20 | Levers learned per scenario (R17) | $5 ANT spreads never fit the risk cap; one trade a week is too slow to learn (L9)
2026-12-20 | Fund split: SPY $70k / ANT $5k / SGOV $25k | SPY backtest beat T-bills after tax (L11)
2026-12-20 | Desk v2 (30-45 DTE VRP credit spreads, rules D1-D8) added beside the sleeves; cheap ping | Client directive; default is cash; replace-or-keep is the client's call (sheet: Rule changes)
2026-12-20 | Benchmark raised: S&P 500 target, T-bills floor | Client: only worth investing if the fund can beat the index; hard limits unchanged
2026-12-20 | Earned sizing on the desk: 0.5% probation, up to 2% per scenario | Client: bigger bets only after consistent wins in similar scenarios
2026-12-20 | Desk per-trade ceiling 2% to 10%; tiers 0.5/2/4/6/8/10% at 0/5/10/15/25/40 proven trades | Client instruction; heat cap stays 10%
2026-12-20 | Earned-sizing ladder compressed: 0.5/2/4/6/8/10% at 0/3/6/9/12/15 proven trades | Client: small firm, short time frame to prove things
2026-12-20 | Client approved the 15-trade ladder; review 2027-01-21 to decide extending it to 40 | Prove the team for a month first
2026-12-20 | Desk universe 4 to 11: added NVDA, AMD, SPCX, AAPL, MSFT, TSLA, AMZN | Client: wider list. First dry screen: all 11 vetoed (AAPL closest at +1.8 pts, needs 3)
2026-12-20 | Desk universe 11 to 17: added health care XLV, IBB, XBI, LLY, UNH, JNJ | Client: look at medical stocks and indexes. First dry screen: LLY passes the volatility gap (+3.4) but its trend is mixed, so no trade
2026-12-22 | Fixed work moved from agents to code: structure, risk and date checks, daily risk list, TEST exits, sheet rows, end of day | Client rule: agents own and tune code. Reviews of a candidate drop from three agent calls to one
2026-12-22 | D8 corrected to the client's directive: Fed, CPI and jobs dates block a second spread within 2 days, not every trade | The notes said any event before expiry; nearly every 30-45 day trade spans a CPI date, so the desk could hardly ever trade
2026-12-22 | D2 support rule now enforced: short puts below the 20-day low, short calls above the 20-day high | In the client's directive, but only an agent checked it
2026-12-22 | Hired data-analyst, data-engineer, data-scientist | Client request
2026-12-22 | Docs rewritten for agents: one task file per message, JSON replies, shared protocol, lessons in one file, versions on the card | Client request; seats start with no memory, so the documents are the conversation
