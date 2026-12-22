---
owner: data-scientist
audience: [portfolio-manager, risk-manager, quant-researcher, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist]
read_when: a GUARDRAIL wake, a sprint review, or tagging a loss the firm could have avoided
updated: 2026-12-22
---
# Firm scorecard (client request, 2026-12-22)
RUN: `python3 ops/metrics.py report`. LOGS: `state/metrics/` (not in git). SHEET: log tabs + Dashboard (`docs/ops/sheet-log.md`).

| Level | Metric | Definition |
|---|---|---|
| Primary | Strategy success rate | winning / closed strategies, total and per type; win = net P&L of all its trades above zero after fees |
| Primary (view) | Types in profit | types with positive revenue / types with a closed strategy |
| Primary | Return vs S&P 500 | fund return minus SPY's with dividends, since the Dec 18, 2026 close |
| Primary | Biggest drop from peak | lowest hourly check vs highest close so far, days below the peak, recovery date |
| Primary | Profit factor | dollars won / lost over closed strategies; target 1.5; wins at 50% of credit and losses at 1.75x need about 78% wins to break even |
| Secondary | Revenue per order | net P&L of closed strategies / their filled orders (entry and exit = two), per type |
| Secondary | Total revenue | net P&L of closed trades; open P&L and T-bill interest are not revenue |
| Guardrail | Missed-change losses | losing trades tagged with a miss: count and dollars by stage |
| Guardrail | Agent health | failed sessions, failed API calls, calls slower than the normal p95 |
| Guardrail | Rule breaks | desk trades that broke D1-D8 / desk trades, re-checked after each fill; target zero |
| Guardrail | Agent consistency | cases right in all three fresh runs / cases (`docs/ops/consistency-cases.md`) |
| Guardrail | AI cost | tokens at list price: desk checks, and everything; per closed strategy; an estimate, not a bill |

## Strategy = every trade deployed together for one idea; scored when its last trade closes
- Desk: same `strategy_id`, `strategy_name` in each decision JSON. Other open trades: `python3 ops/metrics.py strategy <id> <name> <trade_id>...`
- No link = its own strategy. One strategy per trade. ! Closed trades cannot be linked (no regrouping after the result).
- Test trades count in totals, never toward earned sizing.
- Read success rate with revenue: credit spreads win often and small, lose rarely and large.

## Alerts (once a day, last ping before the close)
failed session | failed order call, or over 2% of a seat's calls (20+) | over 10% of calls slower than p95 (per kind of call, earlier days, last 500, at least 50; 5% is normal) | hourly check over 20 minutes late | miss tagged today | desk trade broke a rule (audit, or `python3 ops/metrics.py rule <trade> <rule> <why>`) | thin or missing market data

## Miss stage (one root stage per trade, first tag wins)
| Stage | Seat | Meaning |
|---|---|---|
| event-check | event-analyst | a known or published event was not found before entry |
| data | data-engineer | a quote or price was missing or stale |
| risk-check | risk-manager | a limit or red flag was passed over |
| schedule | code-engineer | the hourly check did not run |
| monitoring | portfolio-manager | the check ran but did not cover the position |
| price-gap | risk-manager | price jumped past the stop between two checks |
| execution | execution-trader | the exit was signalled but did not fill |

AUTO: a stop closing over 10% past its trigger is tagged data, schedule, price-gap or execution. BY HAND: `python3 ops/metrics.py miss <trade_id> <stage> <why>`.
! Review every losing trade for a miss before the debrief. A normal loss inside the plan is not a miss.

## Limits
TEST trades and weekly sleeves are outside D1-D8. AI cost comes from session records on this machine, saved daily. API calls are attributed to the seat that owns the data. Plugin calls are not timed.
