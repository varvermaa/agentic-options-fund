---
id: research.events
title: Event calendar: format and sources
owner: event-analyst
audience: [event-analyst, portfolio-manager, risk-manager]
read_when: adding, checking or sourcing events (earnings, Fed, CPI, jobs)
updated: 2026-12-20
summary: How events are stored in sleeve settings, their effects, and which sources count.
---
# Event calendar

Events live in each sleeve's settings as `events`: `config.json` (ANT) and `sleeves/SPY.json` (SPY).
Format: `{"date": "2027-01-27", "kind": "FOMC", "effect": "half", "source": "<url>"}`.

| Kind | Effect | Source that counts |
|---|---|---|
| ANT earnings | `block` (ANT sleeve) | Anthropic investor relations, the exchange |
| Fed rate decision | `half` (both sleeves) | federalreserve.gov |
| CPI, jobs report | `half` (both sleeves) | bls.gov |
| Other ANT catalysts (lockup, index changes) | `half` unless clearly binary | Company or exchange notices |

Rules: only add an event from a source you opened; mark estimates as unconfirmed in the ledger and do not
add them. An event between today and the expiry affects new entries only (R2). Current list: empty.
