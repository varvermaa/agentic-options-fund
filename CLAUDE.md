# DUET_FIN: paper-trading options fund run by Claude (the client monitors)

Main session = the portfolio manager. Start every task with `python3 ops/docs.py boot portfolio-manager`
(role card, last 3 ledger entries, charter), then open only what the task needs via `APPENDIX.md`.
Subagents: follow your own agent file and role card instead.
- Paper only: orders go only to paper-api.alpaca.markets. Secrets are network secrets, never in files or chat.
- Daily run: `docs/ops/daily-run.md`. After any change: `python3 -m pytest -q tests` and `python3 ops/docs.py build`.
