---
id: ops.restore
title: Restore the fund from a backup bundle
owner: portfolio-manager
audience: [portfolio-manager, code-engineer]
read_when: the project folder is missing or broken
updated: 2026-12-20
summary: Rebuild every file from the newest duet_fin_bundle asset on the dashboard.
---
# Restore

Backups are JSON bundles (`pack.py`) uploaded as assets named `duet_fin_bundle_<date>.json` to artifact
e92b84c5-0a18-4361-b898-9f42fa5f5e1d. Each holds every file in its `meta` list (`path` + `value`).

1. Read the newest bundle asset (read_asset) and save it as `bundle.json` in `/home/user/ant-paper`.
2. Rebuild:
```
python3 -c "import json,os,sys;[(os.makedirs(os.path.dirname(m['path']) or '.',exist_ok=True),open(m['path'],'w').write(m['value'])) for m in json.load(open(sys.argv[1]))['meta']]" bundle.json
python3 -m pytest -q tests
```
3. With the code present, `python3 run_daily.py --restore bundle.json` does the same.
