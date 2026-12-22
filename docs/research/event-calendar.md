---
owner: event-analyst
audience: [event-analyst, portfolio-manager, risk-manager]
read_when: adding, checking or sourcing events (earnings, Fed, CPI, jobs)
updated: 2026-12-22
---
# Event calendar
CONFIRMED = the company's or agency's own page states the date, opened directly or quoted with its URL in a web search result (many official sites cannot be opened from here). A third-party calendar is only an estimate.
WHO: event-analyst finds and sources; the PM records (the seat has no shell).

DESK -> `events.json`: `python3 antpaper/events.py earnings <TICKER> <DATE> confirmed|estimated <source>` | `event <TICKER|MACRO> <DATE> <kind> <source>` | `check <TICKER> <EXPIRY>`
WEEKLY SLEEVES -> `events` in `config.json` (ANT) and `sleeves/SPY.json` (SPY): `{"date": "2027-01-27", "kind": "FOMC", "effect": "half", "source": "<url>"}`

| Kind | Sleeve effect | Source that counts |
|---|---|---|
| ANT earnings | `block` (ANT) | Anthropic investor relations, the exchange |
| Fed rate decision | `half` (both) | federalreserve.gov |
| CPI, jobs report | `half` (both) | bls.gov |
| Other ANT catalysts (lock-up, index change) | `half` unless clearly binary | company or exchange notices |

! Sleeve events: confirmed only; leave estimates out and say so. They affect new entries only (R2). Sleeve list today: empty.
