# Agentic Options Fund

**[Open the live web app](https://main.d2id3vvxoxl2hp.amplifyapp.com)** · [See the architecture](docs/how-it-works.png)

A paper-trading options fund. Python makes the trading decisions; a small team of LLM agents does the judgment work (news, event dates, research, review).
It trades on Alpaca's **paper** account only: the code refuses every other host. Internally it is called DUET_FIN.

> Not investment advice. Claude, the model that runs the agents, is made by Anthropic, the company behind ANT, one of the traded stocks.

## How it works

![Diagram: agents decide and trade on the Alpaca paper account and save code to GitHub, which tests it before AWS may run it; what they learn goes to private S3; AWS Lambda runs every 5 minutes, fills DynamoDB and publishes the app on Amplify; agents look up only what they need](docs/how-it-works.png)

The flow is one way round: **agents -> Alpaca -> AWS -> app -> agents**. Agents only reason and decide. Every figure is worked out by code on AWS, from its own tables.

- **Hourly ping** (`fund.py ping`): sells 30-45 day credit spreads only when implied volatility beats realized volatility by 3 points or more. It exits by rule and wakes an agent only when judgment is needed.
- **Earned size**: each trade starts at 2% of the fund at risk and grows to at most 10% after 15 successful trades in the same scenario.
- **Operating cost**: each week SGOV is bought (`trading/costs.py`; $2,000 in the week of Jan 4, 2027, rising $2,000 each week) as money spent that is never sold, so only the rest is invested.
- **Paused**: the weekly SPY and ANT spreads (`trading/weekly.py`).
- **On paper records only**: a Nasdaq trend rule (`memory/trend.py`) that places no orders.
- **Goal**: beat the S&P 500 after costs and tax, with T-bills as the floor.

## What runs on AWS

Three Lambda functions run whether or not an agent is awake. ExitWatcher closes trades every 5 minutes, Recorder saves the tables every market hour, and Publisher updates the web page after either. Each downloads the `live` branch of this repo and runs its own job in `cloud/tasks.py`.

| Service | Job |
|---|---|
| EventBridge Scheduler | Starts the function every 5 minutes |
| Lambda | Closes trades that are due, then records, calculates and publishes |
| DynamoDB | 13 tables with fixed keys (`cloud/tables.json`), so saving twice changes nothing |
| S3 | Private store: what the fund has learned, and a daily copy of option prices and orders |
| Amplify | Hosts the public web app |
| Secrets Manager | Holds the paper account keys; none are in this repo |
| Cost Explorer | The real bill, read once a week and shown in the app |
| CloudFormation | The whole setup in one file, `cloud/exit-watch.json`, written by `python3 fund.py setup` |

- **It cannot open a trade.** Any order except an exit is refused before it leaves the program. Choosing new trades needs an agent session.
- **Never twice.** AWS and the hourly ping both look for an open order on the same options before sending one.
- **Alerts, not emails.** Closes and failures go into a table and onto the page. The hourly ping reads them and wakes the manager. It also notices when AWS goes quiet.
- **Cost.** About $1 a month; the app shows the running total with Claude's $20 a month.

## The fund's memory

The setup is public; what the fund has learned is not. Lessons, ideas and test results live in private AWS storage: one packed file in S3, and tables in DynamoDB. A copy of this repo starts with an empty memory and fills its own.

Each lesson belongs to one agent or to all. An agent starts with a short instruction and fetches the rest when it needs it:

```
python3 fund.py ask find risk-manager "earnings gap"   # up to 8 titles
python3 fund.py ask read risk-manager "<title>"        # one note
python3 fund.py ask lessons risk-manager               # its lessons and the shared ones
python3 fund.py ask rows trades ticker=SPY             # up to 10 rows of a table
python3 fund.py learnings pack <file>                  # one file to keep somewhere private
```

- **Use**: a new trade is refused unless the memory was searched for that ticker the same day. Exits never need a search.
- **Grow**: a new lesson stays on trial until another agent has tried to disprove it.
- **Prune**: every Friday, lessons are retested, merged or retired.

## Tests and releases

- **On every push and every night**, GitHub runs `quality/gate.py`: contract, lint, types, secrets, private files and all the regression tests.
- **Release**: when a push to `main` passes, GitHub moves the `live` branch to it. AWS runs only `live`, so code that fails never reaches the fund.
- **Undo**: point `live` back to an earlier commit; AWS picks it up within 10 minutes.
- **AWS setup changes** are applied by the manager, so GitHub holds no AWS keys.

## Where to look

| Question | File |
|---|---|
| What shape is the data? | `contracts/schema.graphql` |
| Who owns what, and which limits are locked? | `config/firm.py` |
| What does rule D4 do? | `python3 fund.py brief rule D4` |
| What must the fund do? | `tests/acceptance.json`, tested by `tests/e2e/test_acceptance.py` |
| What has it learned? | `python3 fund.py brain recall <topic>` |
| How is it doing? | The web page, or `python3 fund.py metrics report` |

## Run it

Trading needs only Python 3.12+. Queries and development also need `pip install -r requirements-dev.txt` and `git config core.hooksPath .githooks`.

```
python3 fund.py gate                  # contract, lint, types, policy, secrets, tests
python3 fund.py weekly --sleeve SPY    # preview outside the trade window
```

Alpaca paper keys go in `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY`. Never commit them.

The AWS symbols in the diagram are from the official [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/).
