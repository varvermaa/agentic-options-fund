# Index (generated 2026-12-22 by `ops/docs.py build`; edit file headers, not this page)
Tier 1 is your task file. Search here by <- (read when) only if your reading map has no match. ! Never open a whole folder.

## Seats: level | card | ledger lines
portfolio-manager: main session | `seats/portfolio-manager/ROLE.md` | 81
quant-researcher: opus:medium | `seats/quant-researcher/ROLE.md` | 21
risk-manager: sonnet:medium | `seats/risk-manager/ROLE.md` | 29
event-analyst: sonnet:medium | `seats/event-analyst/ROLE.md` | 29
code-engineer: sonnet:medium | `seats/code-engineer/ROLE.md` | 14
execution-trader: haiku:medium | `seats/execution-trader/ROLE.md` | 14
crowd-panel: haiku:low | `seats/crowd-panel/ROLE.md` | 14
data-analyst: haiku:medium | `seats/data-analyst/ROLE.md` | 14
data-engineer: sonnet:medium | `seats/data-engineer/ROLE.md` | 22
data-scientist: opus:medium | `seats/data-scientist/ROLE.md` | 14

## Fund: file <- read when | reads in 30 days
`docs/fund/charter.md` <- always (tier 1) | 0
`docs/fund/rhythm.md` <- planning or reviewing a sprint, writing a standup, or applying the ladder | 0
`docs/fund/sleeves.md` <- checking capital, a sleeve's settings, or whether a sleeve should close | 2
`docs/fund/team.md` <- you need to know who does what, who may approve something, or whom to @ask | 0

## Rules: file <- read when | reads in 30 days
`docs/rules/changing-rules.md` <- proposing, reviewing or making any change to rules, config or sleeves | 0
`docs/rules/desk.md` <- reviewing a desk candidate, checking a desk guardrail, or changing desk.json | 1
`docs/rules/entry.md` <- deciding, checking or changing how a weekly sleeve trade is opened | 2
`docs/rules/execution.md` <- placing, checking or measuring orders and fills | 0
`docs/rules/exits.md` <- deciding or checking whether an open weekly sleeve position should close | 1
`docs/rules/learning.md` <- you need to know how sleeve levers are chosen or how the fund learns from results | 0
`docs/rules/rationale.md` <- questioning whether a rule makes sense, or before proposing a change | 0

## Playbook: file <- read when | reads in 30 days
`docs/playbook/changelog.md` <- you need the history of rule, playbook and allocation decisions | 0
`docs/playbook/scenarios.md` <- choosing or reviewing which approach fits the current market scenario (weekly sleeves) | 0

## Research: file <- read when | reads in 30 days
`docs/research/backtests.md` <- judging a strategy against a benchmark, or before running a new backtest | 1
`docs/research/data-sources.md` <- fetching market data or wondering why a source fails | 0
`docs/research/event-calendar.md` <- adding, checking or sourcing events (earnings, Fed, CPI, jobs) | 1

## Operations: file <- read when | reads in 30 days
`docs/ops/alpaca.md` <- an Alpaca call fails, or keys or hosts need changing | 0
`docs/ops/automation.md` <- deciding whether a task belongs to an agent or to code, or changing code you own | 0
`docs/ops/consistency-cases.md` <- running the weekly agent consistency test | 0
`docs/ops/desk-run.md` <- a desk ping said WAKE, a candidate needs review, a run failed, or it is end of day | 4
`docs/ops/experiments.md` <- proposing, running or judging a change to a desk setting | 0
`docs/ops/format.md` <- writing or editing any doc, or changing how seats talk | 0
`docs/ops/metrics.md` <- a GUARDRAIL wake, a sprint review, or tagging a loss the firm could have avoided | 1
`docs/ops/protocol.md` <- always (tier 1) | 0
`docs/ops/restore.md` <- the project folder is missing or broken | 0
`docs/ops/sheet-log.md` <- writing to or reading the client's Google Sheet log | 0
`docs/ops/tools.md` <- you are about to call a plugin or MCP tool, or change a seat's tool list | 0

`docs/lessons.md`: 15 lessons with evidence; each seat's own are in its task file

## Records
- Current sprint: `sprints/sprint-01.md`
- Recent standups: `meetings/2026-12-20.md`
- Seat ledgers and archives: `seats/<seat>/LEDGER.md`, `seats/<seat>/archive/`

## Tier 3: code and data
`run_daily.py`: One daily run of a DUET_FIN option sleeve (ANT by default, SPY with --sleeve SPY): quotes, rules R1-R17, paper
`run_desk.py`: DUET_FIN desk v2: a cheap, deterministic ping that wakes the LLM team only when a guardrail or a decision need
`allocate.py`: DUET_FIN reserve sleeve: keep about $25,000 of the paper fund in SGOV (0-3 month T-bill ETF).
`pack.py`: Pack the whole fund (code, docs, seat folders, every sleeve's state and logs) into one restore bundle.
`antpaper/alpaca.py`: Alpaca paper account: market data and paper orders (paper-api only; it cannot touch real money).
`antpaper/broker.py`: Paper ledger for a sleeve's book: fills, cash, marks and settlement. No real-money orders, ever.
`antpaper/data.py`: Chain parsing (Cboe-format files, OCC symbols) and history helpers; live quotes come from antpaper/alpaca.py.
`antpaper/events.py`: Event calendar check for desk candidates (rule D8, the date part). Deterministic: events.json in, vetoes out.
`antpaper/execute.py`: R16 - order execution on the Alpaca paper account (deterministic price ladder).
`antpaper/learner.py`: R17 - learning which lever settings work (a bandit, the simplest kind of reinforcement learning).
`antpaper/pricing.py`: Black-Scholes helpers (no external dependencies).
`antpaper/strategy.py`: Deterministic entry and exit rules. Same inputs -> same decision, every time.
`antpaper/vrp.py`: Desk v2 (rules 2.0.0): VRP credit-spread screener, JSON decision gate, and automatic exits.
`ops/checks.py`: The risk manager's daily checks and the execution trader's fill numbers, as code.
`ops/dashboard_data.py`: Client dashboard data: fund history, summary, sleeves and every trade, as {rows, meta} JSON files.
`ops/dashboard_docs.py`: Write the client dashboard's dataset documents after the daily upload (dashboard 749281c5-ff70-4ddd-afb2-0a6a7
`ops/docs.py`: DUET_FIN docs system: small agent-format files with headers, per-seat reading maps, and the self-evolving APPE
`ops/experiment.py`: Experiments on saved market days: today's desk settings against one proposed change, on the same data.
`ops/fund_report.py`: Client debrief numbers: fund equity, today's %, since start vs T-bills, and each sleeve's last action.
`ops/metrics.py`: Firm scorecard: primary metric, secondary metrics and guardrails, from logs the code writes (docs/ops/metrics.
`ops/pipeline.py`: Market-data pipeline: quality of the saved daily snapshots, and the end-of-day job.
`ops/promote.py`: DUET_FIN capability ladder: apply the sprint review's scores to each seat's model and reasoning effort.
`ops/results.py`: Fund results and the extra guardrails: return vs S&P 500, drawdown, profit factor, rule breaks, agent
`ops/sheet.py`: Everything the Google Sheet needs, as exact cell ranges. The LLM only passes them to the connector.
`ops/talk.py`: Messages between the portfolio manager and the seats (docs/ops/protocol.md): one task file out, one JSON reply
`ops/test_trade.py`: Client-requested TEST trades on the Alpaca paper account, kept out of the sleeves' books and the learner.
`research/backtest.py`: DUET_FIN research: weekly (about 7-day) credit spreads on real historical option prices (Alpaca daily bars).
`tests/test_desk.py`: Desk v2 tests: VRP screen, hard gate, spread pairing, automatic exits (no network).
`tests/test_docs.py`: Docs system tests: headers and limits, the self-evolving appendix, ledger rotation, boot, fund report.
`tests/test_rules.py`: Rule, execution and learner tests on a synthetic Cboe-format chain. Run: python3 -m pytest -q tests
`config.json`, `sleeves/*.json`: weekly sleeve settings (ANT base; sleeve overrides). `desk.json`: desk settings
`state/**/state.json`, `decisions.jsonl`, `rewards.jsonl`, `playbook.json`: each sleeve's book, decisions, rewards, learned table
`research/backtest_results_*.json`: backtest tables

## Health (for the portfolio manager)
- Lint: no problems
- Read-tracking: fund is 2 days old; unread-file review starts at 30 days
