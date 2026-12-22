---
id: ops.metrics
title: Firm scorecard: primary metric, secondary metrics, guardrails
owner: data-scientist
audience: [portfolio-manager, risk-manager, quant-researcher, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist]
read_when: a GUARDRAIL wake, a sprint review, or tagging a loss the firm could have avoided
updated: 2026-12-22
summary: How each metric is defined, logged and alerted, and where it shows in the Google Sheet.
---
# Firm scorecard (client request, 2026-12-22)

Run `python3 ops/metrics.py report`. Logs live in `state/metrics/` (not in git).

| Level | Metric | Definition |
|---|---|---|
| Primary | Strategy success rate | Winning strategies / closed strategies, in total and per strategy type. A win is the net P&L of all its trades above zero after fees. |
| Primary (view) | Types in profit | Strategy types with positive revenue / types with a closed strategy. |
| Primary | Return vs S&P 500 | Fund return minus SPY's return with dividends, since the Dec 18, 2026 close. |
| Primary | Biggest drop from peak | Lowest hourly check against the highest close so far, days below the peak, and the recovery date. |
| Primary | Profit factor | Dollars won / dollars lost over closed strategies. Target 1.5. With wins at 50% of the credit and losses at 1.75x, about 78% of trades must win to break even. |
| Secondary | Revenue per order | Net P&L of closed strategies / their filled orders (entry and exit count as two), per strategy type. |
| Secondary | Total revenue | Net P&L of all closed trades. Open P&L and T-bill interest are not revenue. |
| Guardrail | Missed-change losses | Losing trades tagged with a miss: number and dollars, by pipeline stage. |
| Guardrail | Agent health | Failed sessions, failed API calls, API calls slower than the normal p95. |
| Guardrail | Rule breaks | Desk trades that broke a rule D1-D8 / desk trades. Checked again after each fill, separately from the entry gate. Target zero. |
| Guardrail | Agent consistency | Test cases an agent answered correctly in every one of three fresh runs / its cases (`docs/ops/consistency-cases.md`). |
| Guardrail | AI cost | Tokens at API list prices: desk checks, and everything including building and chat. Per closed strategy. An estimate, not a bill. |

All of these are in the client's Google Sheet: log tabs, and a Dashboard of formulas over them (`docs/ops/sheet-log.md`).

## What counts as one strategy
A strategy is every trade deployed together for one idea. It closes when its last trade closes, and only then is it scored.
- Desk trades: put the same `strategy_id` and `strategy_name` in each decision JSON; the link is made when the order fills.
- Other open trades: `python3 ops/metrics.py strategy <id> <name> <trade_id>...`.
- A trade with no link is a strategy of its own. A trade belongs to one strategy only.
- Closed trades cannot be linked, so winners and losers cannot be regrouped after the result is known.

Test trades count in the totals as their own strategy; they never count toward earned sizing.
Read success rate with revenue: credit spreads win often and small, and lose rarely and large.

## Alerts (checked once a day at the 3:35 pm ET screen)
- Any failed session; any failed order call, or over 2% of a seat's calls failing (20+ calls).
- Over 10% of a seat's calls slower than p95. The p95 is per kind of call, from earlier days (last 500, at least 50).
  By definition 5% of calls pass their own p95, so single slow calls are counted but do not alert.
- An hourly check that did not run within 20 minutes of its slot.
- Any miss tagged that day.
- Any desk trade that broke a rule: found by the audit, or tagged with `python3 ops/metrics.py rule <trade> <rule> <why>`.
- A missing or thin market-data snapshot (`ops/pipeline.py`).

## Where a miss happened (one root stage per trade, first tag wins)
| Stage | Seat | Meaning |
|---|---|---|
| event-check | event-analyst | A known or published event was not found before entry |
| data | quant-researcher | A quote or price was missing or stale |
| risk-check | risk-manager | A limit or red flag was passed over |
| schedule | code-engineer | The hourly check did not run |
| monitoring | portfolio-manager | The check ran but did not cover the position |
| price-gap | risk-manager | Price jumped past the stop between two checks |
| execution | execution-trader | The exit was signalled but did not fill |

Automatic: a stop that closes over 10% past its trigger is tagged data, schedule, price-gap or execution. By hand:
`python3 ops/metrics.py miss <trade_id> <stage> <why>`. Review every losing trade for a miss before the debrief.
A normal loss inside the plan is not a miss.

## Limits
- TEST trades and the weekly sleeves are not under rules D1-D8, so the rule-break count leaves them out.
- AI cost is read from session records on this machine and saved daily, because the records vanish with it.
- API calls are attributed to the seat that owns the data; all seats share one Alpaca login.
- Calls a seat makes through plugins are not timed; the PM logs each seat session by hand.
