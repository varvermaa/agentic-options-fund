# DUET_FIN appendix (generated 2026-12-22 by `ops/docs.py build`; edit file headers, not this page)

You start fresh on every task. **Tier 1, always:** your `seats/<you>/ROLE.md`, the last 3 entries of
your `seats/<you>/LEDGER.md`, and `docs/fund/charter.md`. **Tier 2, only when the task needs it:** find
the file below by *Read when*. **Tier 3, deep reference:** code and data, listed at the end. Never open a
whole folder. List the files you opened under *Files read:* in your ledger entry; this page learns from it.

## Seats
| Seat | Level (model:effort) | Card | Ledger |
|---|---|---|---|
| portfolio-manager | main session (opus) | `seats/portfolio-manager/ROLE.md` | 76 lines |
| quant-researcher | opus:medium | `seats/quant-researcher/ROLE.md` | 24 lines |
| risk-manager | sonnet:medium | `seats/risk-manager/ROLE.md` | 24 lines |
| event-analyst | sonnet:medium | `seats/event-analyst/ROLE.md` | 24 lines |
| code-engineer | sonnet:medium | `seats/code-engineer/ROLE.md` | 17 lines |
| execution-trader | haiku:medium | `seats/execution-trader/ROLE.md` | 17 lines |
| crowd-panel | haiku:low | `seats/crowd-panel/ROLE.md` | 17 lines |
| data-analyst | haiku:medium | `seats/data-analyst/ROLE.md` | 17 lines |
| data-engineer | sonnet:medium | `seats/data-engineer/ROLE.md` | 17 lines |
| data-scientist | opus:medium | `seats/data-scientist/ROLE.md` | 17 lines |

## Fund
| File | Read when | For | Lines | Reads 30d |
|---|---|---|---|---|
| `docs/fund/charter.md` | always, at the start of every task (tier 1) | all | 32 | 0 |
| `docs/fund/rhythm.md` | planning or reviewing a sprint, writing a standup, or applying the ladder | portfolio-manager | 28 | 0 |
| `docs/fund/sleeves.md` | checking capital, a sleeve's settings, or whether a sleeve should close | portfolio-manager, risk-manager, quant-researcher | 29 | 1 |
| `docs/fund/team.md` | you need to know who does what or who may approve something | all | 32 | 0 |

## Rules
| File | Read when | For | Lines | Reads 30d |
|---|---|---|---|---|
| `docs/rules/changing-rules.md` | proposing, reviewing or making any change to rules, config or sleeves | portfolio-manager, quant-researcher, code-engineer, risk-manager | 18 | 0 |
| `docs/rules/desk.md` | reviewing a desk candidate, checking a desk guardrail, or changing desk.json | portfolio-manager, quant-researcher, risk-manager, event-analyst, code-engineer | 38 | 0 |
| `docs/rules/entry.md` | deciding, checking or changing how a trade is opened | portfolio-manager, risk-manager, quant-researcher, code-engineer | 24 | 2 |
| `docs/rules/execution.md` | placing, checking or measuring orders and fills | portfolio-manager, execution-trader, code-engineer, risk-manager | 19 | 0 |
| `docs/rules/exits.md` | deciding or checking whether an open position should close | portfolio-manager, risk-manager, quant-researcher, code-engineer, execution-trader | 21 | 0 |
| `docs/rules/learning.md` | you need to know how levers are chosen or how the fund learns from results | portfolio-manager, quant-researcher, code-engineer | 22 | 0 |
| `docs/rules/rationale.md` | questioning whether a rule makes sense, or before proposing a change | portfolio-manager, quant-researcher | 20 | 0 |

## Playbook
| File | Read when | For | Lines | Reads 30d |
|---|---|---|---|---|
| `docs/playbook/changelog.md` | you need the history of playbook and allocation decisions | portfolio-manager, quant-researcher | 28 | 0 |
| `docs/playbook/scenarios.md` | choosing or reviewing which approach fits the current market scenario | portfolio-manager, quant-researcher, risk-manager | 28 | 0 |

## Research
| File | Read when | For | Lines | Reads 30d |
|---|---|---|---|---|
| `docs/research/backtests.md` | judging a strategy against T-bills, or before running a new backtest | portfolio-manager, quant-researcher | 29 | 1 |
| `docs/research/data-sources.md` | fetching market data or wondering why a source fails | portfolio-manager, quant-researcher, code-engineer, execution-trader | 25 | 0 |
| `docs/research/event-calendar.md` | adding, checking or sourcing events (earnings, Fed, CPI, jobs) | event-analyst, portfolio-manager, risk-manager | 28 | 1 |

## Operations
| File | Read when | For | Lines | Reads 30d |
|---|---|---|---|---|
| `docs/ops/alpaca.md` | an Alpaca call fails, or keys or hosts need changing | portfolio-manager, code-engineer, execution-trader | 19 | 0 |
| `docs/ops/automation.md` | deciding whether a task belongs to an agent or to code, or changing code you own | portfolio-manager, quant-researcher, risk-manager, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist | 54 | 0 |
| `docs/ops/consistency-cases.md` | running the weekly agent consistency test | data-scientist, portfolio-manager | 37 | 0 |
| `docs/ops/daily-run.md` | running, checking or debugging the daily run, or writing the client debrief | portfolio-manager, execution-trader, risk-manager | 29 | 0 |
| `docs/ops/desk-run.md` | a scheduled desk ping said WAKE, or you review a desk candidate or flush the sheet log | portfolio-manager, risk-manager, event-analyst, quant-researcher, execution-trader, data-analyst, data-engineer | 41 | 3 |
| `docs/ops/docs-system.md` | adding, splitting, moving or editing any md file | all | 24 | 0 |
| `docs/ops/experiments.md` | proposing, running or judging a change to a desk setting | data-scientist, quant-researcher, risk-manager, portfolio-manager, data-engineer | 23 | 0 |
| `docs/ops/metrics.md` | a GUARDRAIL wake, a sprint review, or tagging a loss the firm could have avoided | portfolio-manager, risk-manager, quant-researcher, event-analyst, execution-trader, code-engineer, data-analyst, data-engineer, data-scientist | 69 | 1 |
| `docs/ops/restore.md` | the project folder is missing or broken | portfolio-manager, code-engineer | 21 | 0 |
| `docs/ops/sheet-log.md` | writing to or reading the client's Google Sheet log | data-analyst, portfolio-manager, risk-manager, execution-trader | 32 | 0 |
| `docs/ops/templates/sprint.md` | planning sprints/sprint-NN.md or writing its review | portfolio-manager | 21 | 0 |
| `docs/ops/templates/standup.md` | writing meetings/<date>.md after the 3:40 pm run | portfolio-manager | 20 | 0 |
| `docs/ops/tools.md` | you are about to call a plugin or MCP tool (Alpaca MCP, SEC Daily, Headroom, ValuEdge) or change a seat's tool list | portfolio-manager, quant-researcher, risk-manager, event-analyst, execution-trader, code-engineer | 40 | 0 |

## Lessons
- `docs/lessons/L01-moneyness.md`: Divide strike by the price at the quote's time before comparing implied vols. *(for: quant-researcher)*
- `docs/lessons/L02-calibration.md`: Noisy objectives make naive solvers diverge; prefer closed forms. *(for: quant-researcher)*
- `docs/lessons/L03-crowds.md`: An agent crowd is a sanity check, not a signal. *(for: portfolio-manager, quant-researcher, crowd-panel)*
- `docs/lessons/L04-event-vol.md`: Compare weekly implied vol with realized vol over a similar horizon. *(for: quant-researcher, event-analyst)*
- `docs/lessons/L05-never-trades.md`: Check that a new rule can actually trade before relying on it. *(for: portfolio-manager, quant-researcher)*
- `docs/lessons/L06-cboe-blocked.md`: Data the fund depends on needs an API key and terms that allow scripts. *(for: code-engineer, quant-researcher, execution-trader)*
- `docs/lessons/L07-key-pairs.md`: Regenerating Alpaca keys retires the old pair; every saved Secret must match the Key ID. *(for: portfolio-manager, code-engineer)*
- `docs/lessons/L08-outside-sources.md`: From outside repos take ideas that fit (event calendar, breakeven, kill switch), not their data or broker code. *(for: portfolio-manager, quant-researcher)*
- `docs/lessons/L09-levers.md`: Learn widths and deltas with a bandit and shadow books; keep limits and exits fixed. *(for: portfolio-manager, quant-researcher, code-engineer)*
- `docs/lessons/L10-adjusted-prices.md`: Option strikes live in raw prices; a result far above the base rate is a bug until shown otherwise. *(for: quant-researcher, code-engineer)*
- `docs/lessons/L11-sleeves.md`: Split capital into sleeves with their own state and a T-bill reserve; close sleeves that trail T-bills. *(for: portfolio-manager, risk-manager)*
- `docs/lessons/L12-cheap-ping.md`: Run deterministic checks in Python or a shell loop; start an LLM only for decisions. *(for: portfolio-manager, code-engineer)*
- `docs/lessons/L13-keep-client-orders.md`: A client-requested order is changed only on the client's say-so; tell them about any change. *(for: portfolio-manager, execution-trader)*
- `docs/lessons/L14-recheck-queued-orders.md`: Weekend order on ANT filled into a falling open; index-change date and Monday news were not checked, so the entry was stale. *(for: portfolio-manager, event-analyst, risk-manager, execution-trader)*
- `docs/lessons/TEMPLATE.md`: Header and three lines: evidence, lesson, action. *(for: portfolio-manager, quant-researcher)*

## Records (read only the ones you need)
- Current sprint: `sprints/sprint-01.md`
- Recent standups: `meetings/2026-12-20.md`
- Seat ledgers and archives: `seats/<seat>/LEDGER.md`, `seats/<seat>/archive/`

## Tier 3: code and data
| File | What |
|---|---|
| `run_daily.py` | One daily run of a DUET_FIN option sleeve (ANT by default, SPY with --sleeve SPY): quotes, rules R1-R17, paper |
| `run_desk.py` | DUET_FIN desk v2: a cheap, deterministic ping that wakes the LLM team only when a guardrail or a decision need |
| `allocate.py` | DUET_FIN reserve sleeve: keep about $25,000 of the paper fund in SGOV (0-3 month T-bill ETF). |
| `pack.py` | Pack the whole fund (code, docs, seat folders, every sleeve's state and logs) into one restore bundle. |
| `antpaper/alpaca.py` | Alpaca paper account: market data and paper orders (paper-api only; it cannot touch real money). |
| `antpaper/broker.py` | Paper ledger for a sleeve's book: fills, cash, marks and settlement. No real-money orders, ever. |
| `antpaper/data.py` | Chain parsing (Cboe-format files, OCC symbols) and history helpers; live quotes come from antpaper/alpaca.py. |
| `antpaper/events.py` | Event calendar check for desk candidates (rule D8, the date part). Deterministic: events.json in, vetoes out. |
| `antpaper/execute.py` | R16 - order execution on the Alpaca paper account (deterministic price ladder). |
| `antpaper/learner.py` | R17 - learning which lever settings work (a bandit, the simplest kind of reinforcement learning). |
| `antpaper/pricing.py` | Black-Scholes helpers (no external dependencies). |
| `antpaper/strategy.py` | Deterministic entry and exit rules. Same inputs -> same decision, every time. |
| `antpaper/vrp.py` | Desk v2 (rules 2.0.0): VRP credit-spread screener, JSON decision gate, and automatic exits. |
| `ops/checks.py` | The risk manager's daily checks and the execution trader's fill numbers, as code. |
| `ops/dashboard_data.py` | Client dashboard data: fund history, summary, sleeves and every trade, as {rows, meta} JSON files. |
| `ops/dashboard_docs.py` | Write the client dashboard's dataset documents after the daily upload (dashboard 749281c5-ff70-4ddd-afb2-0a6a7 |
| `ops/docs.py` | DUET_FIN docs system: small files with headers, per-seat reading maps, and the self-evolving APPENDIX.md. |
| `ops/experiment.py` | Experiments on saved market days: today's desk settings against one proposed change, on the same data. |
| `ops/fund_report.py` | Client debrief numbers: fund equity, today's %, since start vs T-bills, and each sleeve's last action. |
| `ops/metrics.py` | Firm scorecard: primary metric, secondary metrics and guardrails, from logs the code writes (docs/ops/metrics. |
| `ops/pipeline.py` | Market-data pipeline: quality of the saved daily snapshots, and the end-of-day job. |
| `ops/promote.py` | DUET_FIN capability ladder: apply the sprint review's scores to each seat's model and reasoning effort. |
| `ops/results.py` | Fund results and the extra guardrails: return vs S&P 500, drawdown, profit factor, rule breaks, agent |
| `ops/sheet.py` | Everything the Google Sheet needs, as exact cell ranges. The LLM only passes them to the connector. |
| `ops/test_trade.py` | Client-requested TEST trades on the Alpaca paper account, kept out of the sleeves' books and the learner. |
| `research/backtest.py` | DUET_FIN research: weekly (about 7-day) credit spreads on real historical option prices (Alpaca daily bars). |
| `tests/test_desk.py` | Desk v2 tests: VRP screen, hard gate, spread pairing, automatic exits (no network). |
| `tests/test_docs.py` | Docs system tests: headers and limits, the self-evolving appendix, ledger rotation, boot, fund report. |
| `tests/test_rules.py` | Rule, execution and learner tests on a synthetic Cboe-format chain. Run: python3 -m pytest -q tests |
| `config.json`, `sleeves/*.json` | Rule settings (ANT base; sleeve overrides) |
| `state/**/state.json`, `decisions.jsonl`, `rewards.jsonl`, `playbook.json` | Each sleeve's book, decision log, rewards, learned playbook |
| `research/backtest_results_*.json` | Backtest tables |

## Health (for the portfolio manager)
- Lint: no problems
- Read-tracking: fund is 2 days old; unread-file review starts at 30 days
