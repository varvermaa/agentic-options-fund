#!/usr/bin/env python3
"""Pack the whole fund (code, docs, seat folders, every sleeve's state and logs) into one restore bundle.
  python3 pack.py <out.json>     then upload it to the dashboard (docs/ops/restore.md)."""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_daily  # noqa: E402

os.chdir(HERE)
files = list(run_daily.SOURCE_FILES) + ["pack.py", "CLAUDE.md", "AGENT.md", "APPENDIX.md"]
for pat in ("docs/**/*.md", "seats/**/*.md", ".claude/agents/*.md", "sprints/*", "meetings/*.md",
            "ops/*.json", "ops/*.jsonl", "meetings/*.json", "sleeves/*.json", "research/*.py", "tests/*.py"):
    files += sorted(p for p in glob.glob(pat, recursive=True) if os.path.isfile(p))
files += [p for p in glob.glob("state/**/*", recursive=True)
          if os.path.isfile(p) and "/raw/" not in p and p.endswith((".json", ".jsonl", "alpaca_key_id", "HALT"))]
files += [p for p in glob.glob("research/*.json") + glob.glob("research/*.log")]
meta = [{"label": p, "path": p, "value": open(p).read(), "type": "code"} for p in dict.fromkeys(files) if os.path.exists(p)]
out = sys.argv[1] if len(sys.argv) > 1 else "duet_fin_bundle.json"
json.dump({"rows": [{"path": m["path"], "chars": len(m["value"])} for m in meta], "meta": meta}, open(out, "w"))
print(out, len(meta), "files")
