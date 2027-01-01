#!/usr/bin/env python3
"""Market-data pipeline: quality of the saved daily snapshots, and the end-of-day job.

  python3 fund.py pipeline check [YYYY-MM-DD]   # one line per problem; no output = clean
  python3 fund.py pipeline records              # paper trades and missed-change losses from state/ into records/
  python3 fund.py pipeline eod                  # save day, records and trend test, follow refused trades, gate, backup bundle, learnings pack, raw-data archive, commit, push
"""
import datetime as dt
import glob
import json
import os
import subprocess
import sys
import zipfile
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from config.firm import BACKUP_ARTIFACT
from reporting import metrics
from reporting.web_data import MISSED_CAUSES
from trading.snapshots import RAW, check

SLEEVE_STATE_FILES = {"ANT": "state/state.json", "SPY": "state/SPY/state.json"}


def paper_trades() -> list[dict[str, Any]]:
    """Every shadow-book trade of both weekly tests, oldest first; the id does not change when a trade closes."""
    found: list[tuple[tuple[str, str, str, int], dict[str, Any]]] = []
    for ticker, name in SLEEVE_STATE_FILES.items():
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            continue
        with open(path) as f:
            books = json.load(f).get("shadow_books", {})
        for setting, book in books.items():
            for t in [*book["positions"], *book["closed"]]:
                shut = "closed" in t
                row = {"trade_id": f"{ticker}-{setting}-{t['id']}", "ticker": ticker, "setting": setting, "opened": t["opened"][:10],
                       "structure": t["structure"].replace("_", " "), "strikes": "/".join(f"{leg['strike']:g}" for leg in t["legs"]), "expiry": t["expiry"],
                       "contracts": t["contracts"], "entry_per_share": t["entry_per_share"], "status": "closed" if shut else "open",
                       "closed": t["closed"][:10] if shut else None, "result": t["pnl"] if shut else None}
                found.append(((t.get("opened_asof", t["opened"]), ticker, setting, t["id"]), row))
    return [row for _, row in sorted(found, key=lambda x: x[0])]


def missed_trades() -> list[dict[str, Any]]:
    """Each losing trade with a missed change, counted at its first-tagged cause, oldest close first."""
    closed = {t["id"]: t for t in metrics.trades()}
    first: dict[str, str] = {}
    for m in metrics.rows("misses.jsonl"):
        first.setdefault(m["trade"], m["stage"])
    lost = sorted((t["closed"], trade, stage) for trade, stage in first.items() if (t := closed.get(trade)) and t["pnl"] < 0)
    return [{"trade": trade, "cause": MISSED_CAUSES[stage], "dollars": closed[trade]["pnl"]} for _, trade, stage in lost]


def save_records() -> list[str]:
    """Replaces each record file whole; a file that cannot be rebuilt keeps its old rows and is named."""
    failed = []
    for name, build in (("paper_trades", paper_trades), ("missed", missed_trades)):
        path = os.path.join(HERE, "records", f"{name}.jsonl")
        try:
            text = "".join(json.dumps(row) + "\n" for row in build())
            with open(path + ".tmp", "w") as f:
                f.write(text)
            os.replace(path + ".tmp", path)
        except Exception as e:
            failed.append(f"records/{name}.jsonl not saved: {type(e).__name__}: {str(e)[:200]}")
    return failed


def eod(day: dt.date) -> bool:
    def sh(*c: str) -> bool:
        r = subprocess.run(c, cwd=HERE, capture_output=True, text=True)
        print(("ok   " if r.returncode == 0 else "FAIL ") + " ".join(c)[:90] + ("" if r.returncode == 0 else "\n" + (r.stdout + r.stderr)[-800:]))
        return r.returncode == 0
    saved = sh(sys.executable, "memory/brain.py", "save-day")
    sh(sys.executable, "quality/pipeline.py", "records")
    trended = sh(sys.executable, "memory/trend.py")
    sh(sys.executable, "memory/brain_score.py", "follow")
    ok = sh(sys.executable, "quality/gate.py") and saved and trended
    sh(sys.executable, "quality/pack.py", f"duet_fin_bundle_{day}.json")
    sh(sys.executable, "memory/learnings.py", "pack", "learnings.tar.gz")
    print("next put learnings.tar.gz under learnings/ in the private AWS store, then python3 fund.py learnings stored")
    files = sorted(glob.glob(os.path.join(RAW, f"{day:%Y%m%d}_*.gz")))
    if files:
        with zipfile.ZipFile(os.path.join(HERE, f"duet_fin_bundle_raw_{day}.zip"), "w") as t:
            for f in files:
                t.write(f, os.path.basename(f))
        print(f"ok   archived {len(files)} raw snapshots")
    print(f"next upload duet_fin_bundle_{day}.json and duet_fin_bundle_raw_{day}.zip to artifact {BACKUP_ARTIFACT}")
    if not ok:
        print("FAIL not pushed: saving the day, the trend test or the gate failed")
        return False
    sh("git", "add", "-A")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=HERE).returncode:
        ok = sh("git", "commit", "-m", f"Daily changes {day}")
    return ok and sh("git", "push", "origin", "main")


if __name__ == "__main__":
    from trading import desk
    today = dt.datetime.now(desk.ET).date()
    if sys.argv[1:2] == ["check"]:
        d = dt.date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else today
        print("\n".join(check(d, [u["symbol"] for u in desk.cfg_load()["universe"]])) or "clean")
    elif sys.argv[1:] == ["records"]:
        sys.exit("\n".join(save_records()) or None)
    elif sys.argv[1:] == ["eod"]:
        sys.exit(not eod(today))
    else:
        sys.exit(__doc__)
