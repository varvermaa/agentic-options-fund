# Agentic Options Fund

A paper-trading options fund. Python makes the trading decisions; a small team of LLM agents does the judgment work (news, event dates, research, review).
It trades on Alpaca's **paper** account only: the code refuses every other host. Internally it is called DUET_FIN.

> Not investment advice. Claude, the model that runs the agents, is made by Anthropic, the company behind ANT, one of the traded stocks.

## How it works

- **Hourly ping** (`run_desk.py ping`): sells 30-45 day credit spreads only when implied volatility beats realized volatility by 3 points or more. It exits by rule and wakes an agent only when judgment is needed.
- **Earned size**: each trade starts at 0.5% of the fund at risk and grows to at most 10% after 15 successful trades in the same scenario.
- **Weekly sleeves and operating cost**: SPY and ANT weekly spreads (`run_daily.py`), and each week $10,000 buys SGOV (`allocate.py`) as money spent that is never sold, so only the rest is invested.
- **Goal**: beat the S&P 500 after costs and tax, with T-bills as the floor.

## Where to look

| Question | File |
|---|---|
| What shape is the data? | `schema.graphql` |
| Who owns what, and which limits are locked? | `antpaper/firm.py` |
| What does rule D4 do? | `python3 ops/brief.py rule D4` |
| What must the fund do? | `tests/acceptance.json`, tested by `tests/e2e/test_acceptance.py` |
| How is it doing? | `python3 ops/metrics.py report` |

## Run it

Trading needs only Python 3.12+. Queries and development also need `pip install -r requirements-dev.txt` and `git config core.hooksPath .githooks`.

```
python3 ops/gate.py                  # contract, lint, types, policy, secrets, tests
python3 run_daily.py --sleeve SPY    # preview outside the trade window
```

Alpaca paper keys go in `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY`. Never commit them.
