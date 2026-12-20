---
id: ops.docs
title: How the docs work: tiers, headers, limits, the appendix
owner: portfolio-manager
audience: [all]
read_when: adding, splitting, moving or editing any md file
updated: 2026-12-20
summary: Tiers, file headers, size limits, ledger entries with 'Files read', and how APPENDIX.md evolves.
pinned: true
---
# Docs system

- **Tiers.** 1: your role card, your ledger tail, the charter (always). 2: files from your reading map or
  `APPENDIX.md` that the task needs. 3: code and data. Never open a whole folder.
- **Headers.** Every file in `docs/` and `seats/` starts with: id, title, owner, audience (seats or all),
  read_when, updated, summary (optional max_lines, pinned). `read_when` is what readers search by.
- **Limits.** Docs 100 lines, lessons 25, role cards 70, ledgers 150, history 120. Over the limit: split
  by subject (a ledger is rotated into `seats/<seat>/archive/` by `python3 ops/docs.py rotate`).
- **One home per fact.** Link to the file that owns a fact instead of copying it.
- **Ledger entries list `Files read:`.** A seat that reads a doc outside its audience 3+ times in 30 days is
  added to the doc's audience automatically; unread docs and stale docs are flagged in APPENDIX Health.
- **Build.** `python3 ops/docs.py build` rewrites every role card's reading map and `APPENDIX.md`; run it
  after any doc change (the daily run does). `python3 ops/docs.py check` must pass (tests run it).
- **New doc:** pick the folder (fund, rules, playbook, research, ops, lessons), add the header, build.
