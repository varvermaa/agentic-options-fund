---
id: lessons.L13
title: L13: never cancel what the client asked for
owner: portfolio-manager
audience: [portfolio-manager, execution-trader]
read_when: about to cancel, replace or close any order or position
updated: 2026-12-20
summary: A client-requested order is changed only on the client's say-so; tell them about any change.
---
# L13 - 2026-12-20 - Cancelled the client's test orders unasked
- Evidence: after the client asked for two test trades, the PM cancelled them while building the new desk and the sheet still said "queued".
- Lesson: an order the client asked for is theirs to change. Other work does not justify touching it; if it conflicts, ask or say so first.
- Action: re-placed both (TEST-*-r2); the PM states every order change in the next message and the log. See `docs/rules/desk.md` for how tests are excluded from desk exits.
