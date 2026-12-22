---
owner: portfolio-manager
audience: [portfolio-manager, code-engineer, data-engineer]
read_when: the project folder is missing or broken
updated: 2026-12-22
---
# Restore
SOURCE: GitHub `varvermaa/agentic-options-fund` has the code and docs. `state/` exists only in bundles: assets `duet_fin_bundle_<date>.json` on artifact e92b84c5-0a18-4361-b898-9f42fa5f5e1d; every file is in `meta` (`path` + `value`).
1. Read the newest bundle asset (read_asset) -> save as `bundle.json` in `/home/user/ant-paper`.
2. Code present: `python3 run_daily.py --restore bundle.json`. Code missing:
```
python3 -c "import json,os,sys;[(os.makedirs(os.path.dirname(m['path']) or '.',exist_ok=True),open(m['path'],'w').write(m['value'])) for m in json.load(open(sys.argv[1]))['meta']]" bundle.json
```
3. `python3 -m pytest -q tests`
