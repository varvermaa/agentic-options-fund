---
id: ops.alpaca
title: Alpaca paper account: keys, hosts, errors
owner: portfolio-manager
audience: [portfolio-manager, code-engineer, execution-trader]
read_when: an Alpaca call fails, or keys or hosts need changing
updated: 2026-12-20
summary: Two hosts, two headers, network secrets, and what 401s mean.
---
# Alpaca paper account

- Hosts: `paper-api.alpaca.markets` (account, contracts, orders) and `data.alpaca.markets` (quotes, bars).
- Auth: header `APCA-API-KEY-ID` (Key ID from `state/alpaca_key_id`) and `APCA-API-SECRET-KEY`, which is a
  network secret the proxy adds; code sends the placeholder `proxy-injected`. Never store the Secret.
- A 401 on one host only: that host's saved Secret does not match the current key pair. Regenerating keys
  in Alpaca retires the old pair (L7): the client re-saves the Secret for both hosts, and the Key ID file is updated.
- Username/password sign-in works only for Alpaca's Broker API, not for trading keys.
- Paper account: $100,000 default balance, options level 3 (spreads). Stock orders placed while the market
  is closed queue for the next open; option orders need market hours.
