---
owner: data-engineer
audience: [data-engineer, portfolio-manager]
read_when: looking for past data-engineer work
updated: 2026-12-22
---
# data-engineer ledger (newest last; written by `ops/talk.py reply`)

### 2026-12-22 - Hired
- Scenario: n/a
- Files read: none
- Steps: seat opened by the portfolio manager at the client's request.
- Outcome: n/a
- Next time: follow the current approach on your card.

### 2026-12-22 - Measure whether C++ would help this fund scale: how does Python screening time grow with the number of tickers, compared with network time? (T1222-1419-data-engineer)
- Scenario: n/a
- Files read: antpaper/vrp.py, antpaper/alpaca.py, run_desk.py, desk.json, ops/talk.py, ops/metrics.py, antpaper/events.py, state/metrics/api_202612.jsonl, state/desk/raw/20261221_*.json.gz
- Answer: {"compute_seconds": {"17": {"screen": 0.0042, "all_local": 1.12}, "170": {"screen": 0.041, "all_local": 11.3}, "1700": {"screen": 0.47, "all_local": 112}}, "network_seconds": {"basis": "54/540/5400 calls, serial at 0.12 s; floor from 200/min after a 200 burst", "17": {"serial": 6.5, "rate_floor": 0}, "170": {"serial": 65, "rate_floor": 102}, "1700": {"serial": 648, "rate_floor": 1560}}, "bottle...
- Against: One afternoon, one snapshot day with 0 candidates, 4 live calls. More strikes, history or parameter sweeps would raise compute; parallel fetching would cut latency but not the rate cap.
- Outcome: success (confidence 85; Met: compute measured at 17/170/1700. Network is measured per call and logged, then extrapolated to the counts.)
- Next time: Profile the whole path, not just the named function: here the archive write was 89% of local time.
