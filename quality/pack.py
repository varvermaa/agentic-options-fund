#!/usr/bin/env python3
"""Pack every tracked file plus the fund's state into one restore bundle: `python3 fund.py pack <out.json>`."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_SUFFIXES = {".json", ".jsonl"}
STATE_NAMES = {"alpaca_key_id", "HALT"}


def tracked_files() -> list[Path]:
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return [ROOT / name for name in listed if (ROOT / name).is_file()]


def state_files() -> list[Path]:
    kept = (p for p in sorted((ROOT / "state").rglob("*")) if p.is_file() and "raw" not in p.parts)
    return [p for p in kept if p.suffix in STATE_SUFFIXES or p.name in STATE_NAMES]


def is_text(path: Path) -> bool:
    """A binary file stays out: the clone that comes before a restore already holds it."""
    return b"\0" not in path.read_bytes()


def pack(out: str) -> int:
    kept = [p for p in tracked_files() + state_files() if is_text(p)]
    files = [{"label": name, "path": name, "value": p.read_text(), "type": "code"} for p in kept for name in [str(p.relative_to(ROOT))]]
    Path(out).write_text(json.dumps({"rows": [{"path": f["path"], "chars": len(f["value"])} for f in files], "meta": files}))
    return len(files)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "duet_fin_bundle.json"
    print(target, pack(target), "files")
