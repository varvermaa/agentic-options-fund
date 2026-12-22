---
owner: portfolio-manager
audience: [portfolio-manager, code-engineer, execution-trader, data-engineer]
read_when: an Alpaca call fails, or keys or hosts need changing
updated: 2026-12-22
---
# Alpaca paper account
HOSTS: `paper-api.alpaca.markets` (account, contracts, orders), `data.alpaca.markets` (quotes, bars).
AUTH: header `APCA-API-KEY-ID` from `state/alpaca_key_id`; header `APCA-API-SECRET-KEY` is a network secret, code sends the placeholder `proxy-injected`. ! Never store the Secret.
401 ON ONE HOST: its saved Secret is from another key pair. Regenerating keys retires the old pair (L07) -> client re-saves the Secret for both hosts, PM updates the Key ID file.
USERNAME/PASSWORD login: Broker API only, not trading keys.
ACCOUNT: options level 3 (spreads). Stock orders sent while closed queue for the open; option orders need market hours.
