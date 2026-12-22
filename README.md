# Agentic Options Fund

A paper-trading options fund run by a team of LLM agents. Trading decisions come from deterministic Python
rules. The agents run the operations a real desk needs (research, risk, events, engineering, execution
review), and a small reinforcement-learning loop tunes the strategy within fixed risk limits.

Internally the fund is called **DUET_FIN**. It trades on Alpaca's **paper** account only: the code refuses
any host except the paper trading and market-data APIs.

> Not investment advice. Claude, the model that runs the agents, is made by Anthropic, the company behind
> ANT, one of the traded stocks.

## What it does

- **Desk v2 (30-45 DTE VRP credit spreads)** ([docs/rules/desk.md](docs/rules/desk.md)): trades only when 30-day implied vol beats
  realized vol by 3+ points; earned risk per trade (starts 0.5%, cap 10%), 10% total heat, one position per sector; exits at 50% profit, a 1.75x-credit stop or 7 DTE.
  A deterministic ping (`run_desk.py`, exit code 0 = quiet, 10 = wake) runs every hour and starts the LLM team
  only when a candidate, an exit or an alarm needs judgment, so quiet hours cost no tokens
  ([ops/listener.sh](ops/listener.sh) does the same from plain cron). Every decision is logged to a Google Sheet.
- **Three sleeves, $100k paper capital:** weekly SPY option spreads ($70k), weekly ANT option spreads ($5k), and a
  T-bill reserve in SGOV ($25k). The goal is to beat T-bills after costs and tax, or close.
- **Deterministic rules R1-R17** ([docs/rules/](docs/rules/)): risk gates, an event calendar, a volatility regime
  (implied vs realized vol), trend, structure choice, delta-based strikes, credit floors, sizing, exits, and execution.
  Same inputs give the same decision, and every run saves its raw quotes, so any decision can be replayed.
- **Execution** ([antpaper/execute.py](antpaper/execute.py)): multi-leg limit orders that step from the model
  price toward the natural price on a fixed ladder, then cancel if unfilled. The books record the actual fills.
- **Learning (R17)** ([antpaper/learner.py](antpaper/learner.py)): Thompson sampling over strategy settings
  (spread width × short delta), learned per market scenario (volatility regime × trend) with hierarchical
  shrinkage. Shadow books for every setting speed up learning. A setting is retired in a scenario when its
  belief is clearly negative. The random draw is seeded by the date, so runs stay replayable.
- **Backtests** ([research/backtest.py](research/backtest.py)): weekly credit spreads on real historical
  option prices (Feb 2024 - Dec 2026), with slippage, fees and tax. SPY put spreads at 0.16-0.25 delta returned
  about +0.9% to +1.3% a month after tax, vs +0.25% for T-bills. One caveat: the period was mostly rising.
  A bug caught along the way: dividend-adjusted closes made a strategy look like +15% a month.

## What it is measured on

Full definitions, alerts and limits: [docs/ops/metrics.md](docs/ops/metrics.md). A strategy is all trades deployed together for one idea.

| Level | Metrics |
|---|---|
| Primary | Strategy success rate; return vs the S&P 500; biggest drop from peak; profit factor |
| Secondary | Revenue per order, by strategy type; total revenue |
| Guardrails | Losses from missed changes, by pipeline stage; agent health (failed sessions, failed calls, calls slower than p95); rule breaks; agent consistency; AI cost |

`python3 ops/metrics.py report` prints them all. The client reads the same numbers on a Google Sheet dashboard built from formulas over the logs.

## The agent team

Fixed steps are code; each agent owns part of that code and tunes it toward a metric ([docs/ops/automation.md](docs/ops/automation.md)).
Changes to settings go through registered experiments ([docs/ops/experiments.md](docs/ops/experiments.md)).

| Seat | Model (starting level) | Job |
|---|---|---|
| Portfolio manager | main session (Opus) | Runs the day and has the final call within the rules |
| Quant researcher | Opus | Backtests, volatility research, evidence for rule changes |
| Risk manager | Sonnet | Independent checks against hard limits; can force a halt |
| Event analyst | Sonnet | Earnings, Fed, CPI and jobs dates from official sources |
| Code engineer | Sonnet | Implements approved changes with tests |
| Execution trader | Haiku | Fill quality, slippage, data quality |
| Data scientist | Opus | Designs and judges experiments on the target metrics |
| Data engineer | Sonnet | Market-data capture, quality, latency, backups |
| Data analyst | Haiku | The client's Google Sheet: logs and dashboard |
| Crowd panel | Haiku | Many cheap independent calls, as a sanity check only |

Agents start with no memory, so the documents are the conversation. The portfolio manager sends one task file
([ops/talk.py](ops/talk.py)) holding the charter, the seat's card, its lessons, its last results and the task. The seat answers with one
JSON reply: evidence with sources, what it assumed, the case against itself, then the answer. Code rejects a reply that cites a missing
file, and writes the seat's ledger. Protocol: [docs/ops/protocol.md](docs/ops/protocol.md). Seven-day sprints give each seat a research task. A capability ladder
([ops/promote.py](ops/promote.py)) moves seats up or down in reasoning effort and model tier based on sprint
scores: an allocation rule, not motivation.

## Docs that agents can navigate

Every doc except this page is written for agents: one fact per line, fixed keys, `!` for hard rules ([docs/ops/format.md](docs/ops/format.md)).

They load knowledge in tiers rather than all at once:
- **Tier 1:** the task file.
- **Tier 2:** small docs with headers (who they're for, when to read them).
- **Tier 3:** code.

[ops/docs.py](ops/docs.py) checks headers and size limits, rotates ledgers, builds each seat's reading map, and
generates [APPENDIX.md](APPENDIX.md). The appendix evolves: when a seat keeps reading a doc outside its audience
(logged as "Files read:"), it is added to that seat's map. Unread and stale docs are flagged.

## Layout

```
antpaper/      strategy rules, pricing, Alpaca client, execution ladder, paper ledger, learner
run_daily.py   one daily run of a sleeve (live in the last 30 minutes before the close, else preview)
allocate.py    T-bill reserve
ops/           metrics, daily checks, data pipeline, experiments, sheet sync, docs system, capability ladder, client report, dashboard data, test orders
research/      backtests on historical option prices
docs/          charter, rules, playbook, research notes, procedures, lessons
seats/         one folder per agent: ROLE.md (its card), LEDGER.md (its log)
.claude/agents subagent definitions (model, effort, tools) that boot from the role cards
tests/         rules, desk, execution, learner, metrics, docs system
```

## Run it

Python 3.10+, standard library only (pytest for tests).

```
python3 -m pytest -q tests
python3 run_daily.py --sleeve SPY                                         # preview outside the trade window
python3 run_daily.py --sleeve ANT --snap state/raw/<stamp>_snap.json.gz --now "2026-12-21 15:40"   # replay
python3 ops/fund_report.py                                                # 3-line client debrief
```

Alpaca paper keys: the Key ID goes in `APCA_API_KEY_ID` (or `state/alpaca_key_id`), the Secret in
`APCA_API_SECRET_KEY`. Never commit either; `state/` is git-ignored.
