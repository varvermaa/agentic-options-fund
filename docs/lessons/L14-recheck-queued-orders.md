---
id: lessons.L14
title: L14: re-check news and price before a queued order can fill
owner: portfolio-manager
audience: [portfolio-manager, event-analyst, risk-manager, execution-trader]
read_when: about to queue an order while the market is closed, or to trade a stock after a sharp run-up
updated: 2026-12-22
summary: Weekend order on ANT filled into a falling open; index-change date and Monday news were not checked, so the entry was stale.
---
# L14 - 2026-12-22 - ANT test spread sold into a falling open
- Evidence: 143/138P chosen Dec 20 from Friday's $155 close, after +13% that day and +89% since Nov 24. ANT joined the Nasdaq 100 (reported Dec 21); the event review missed it though its card lists index changes. Alpaca news on Dec 21, 7:33 am ET (data-center collapse) was before the open; nobody looked. The fill at 1.50 vs a 1.07 limit meant the puts had already jumped.
- Lesson: an order queued while the market is closed is priced on old facts. A much better fill than the limit on a credit spread is a warning, not a gift. The desk screen would have refused this trade (trend unknown, short delta 0.30).
- Action: do not queue option entries over a close; enter only in the live window. Event review reads Alpaca news by ticker and checks index changes. One trade does not prove a rule wrong, so no entry rule changes yet.
