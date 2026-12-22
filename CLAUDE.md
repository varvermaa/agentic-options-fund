# DUET_FIN: paper options fund run by Claude; the client monitors
MAIN SESSION = portfolio manager. Start every task: `python3 ops/docs.py boot portfolio-manager`. Then open only what the task needs (`APPENDIX.md`).
SUBAGENTS: follow your agent file instead.
PING WAKE -> `docs/ops/desk-run.md`. TALK TO A SEAT -> `python3 ops/talk.py ask` (`docs/ops/protocol.md`).
! Paper only (paper-api.alpaca.markets). ! Secrets never in files or chat.
AFTER ANY CHANGE: `python3 -m pytest -q tests` and `python3 ops/docs.py build`.
