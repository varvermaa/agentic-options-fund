#!/usr/bin/env python3
"""Market-data pipeline: quality of the saved daily snapshots, and the end-of-day job.

  python3 ops/pipeline.py check [YYYY-MM-DD]   # one line per problem; no output = clean
  python3 ops/pipeline.py eod                  # gate, backup bundle, raw-data archive, commit, push
"""
import datetime as dt
import glob
import gzip
import json
import os
import subprocess
import sys
import zipfile
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
from antpaper.firm import BACKUP_ARTIFACT

RAW = os.path.join(HERE, "state", "desk", "raw")
MIN_TWO_SIDED_QUOTE_SHARE = 0.5


def quality(name: str, day: dt.date, raw: dict[str, Any]) -> list[str]:
    """Problems in one ticker's saved snapshot."""
    snaps, bars, bad = raw.get("option_snapshots") or {}, raw.get("bars") or [], []
    quoted = sum(1 for s in snaps.values() if (s.get("latestQuote") or {}).get("bp", 0) > 0 and (s.get("latestQuote") or {}).get("ap", 0) > 0)
    if not snaps:
        bad.append(f"{name}: no option data")
    elif quoted < MIN_TWO_SIDED_QUOTE_SHARE * len(snaps):
        bad.append(f"{name}: only {quoted} of {len(snaps)} options have a two-sided quote")
    if not bars or (day - dt.date.fromisoformat(bars[-1]["date"])).days > 5:
        bad.append(f"{name}: price history is stale or empty")
    return bad


def check(day: dt.date, universe: list[str]) -> list[str]:
    bad: list[str] = []
    for name in universe:
        try:
            bad += quality(name, day, json.load(gzip.open(os.path.join(RAW, f"{day:%Y%m%d}_{name}.json.gz"), "rt")))
        except (OSError, ValueError) as e:
            bad.append(f"{name}: no saved snapshot ({type(e).__name__})")
    return bad


def eod(day: dt.date) -> bool:
    def sh(*c: str) -> bool:
        r = subprocess.run(c, cwd=HERE, capture_output=True, text=True)
        print(("ok   " if r.returncode == 0 else "FAIL ") + " ".join(c)[:90] + ("" if r.returncode == 0 else "\n" + (r.stdout + r.stderr)[-800:]))
        return r.returncode == 0
    ok = sh(sys.executable, "ops/gate.py")
    sh(sys.executable, "pack.py", f"duet_fin_bundle_{day}.json")
    files = sorted(glob.glob(os.path.join(RAW, f"{day:%Y%m%d}_*.gz")))
    if files:
        with zipfile.ZipFile(os.path.join(HERE, f"duet_fin_bundle_raw_{day}.zip"), "w") as t:
            for f in files:
                t.write(f, os.path.basename(f))
        print(f"ok   archived {len(files)} raw snapshots")
    print(f"next upload duet_fin_bundle_{day}.json and duet_fin_bundle_raw_{day}.zip to artifact {BACKUP_ARTIFACT}")
    if not ok:
        print("FAIL not pushed: the gate failed")
        return False
    sh("git", "add", "-A")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=HERE).returncode:
        ok = sh("git", "commit", "-m", f"Learnings {day}")
    return ok and sh("git", "push", "origin", "main")


if __name__ == "__main__":
    import run_desk
    today = dt.datetime.now(run_desk.ET).date()
    if sys.argv[1:2] == ["check"]:
        d = dt.date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else today
        print("\n".join(check(d, [u["symbol"] for u in run_desk.cfg_load()["universe"]])) or "clean")
    elif sys.argv[1:] == ["eod"]:
        sys.exit(not eod(today))
    else:
        sys.exit(__doc__)
