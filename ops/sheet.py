#!/usr/bin/env python3
"""Computes the Google Sheet's exact cell ranges; the LLM only passes them to the connector.

  python3 ops/sheet.py plan    (JSON [{"range", "values"}]: one update_values call each; null leaves the cell alone)
  python3 ops/sheet.py done    (after every call succeeded: moves the row counters and clears what was sent)
"""
import json
import os
import re
import sys
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
from ops import metrics

AUTO = {"Decisions": "HWZ", "Orders & fills": "J", "Positions & exits": "RST", "Daily debrief": "CDF"}
FULL_ROWS = re.compile(r"(?P<tab>'.+')!A(?P<first>\d+):(?P<end>[A-Z]+)(?P<last>\d+)")
QUEUE = os.path.join(HERE, "state", "desk", "sheet_queue.jsonl")
F = {k: os.path.join(metrics.DIR, f"sheet_{k}.json") for k in ("rows", "pending", "synced")}


def _load(p: str, default: Any) -> Any:
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return default


def plan_queue(items: list[dict[str, Any]], counters: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Turn queued rows and cell updates into ranges. counters = {"next": {tab: row}, "pos": {trade id: row}}."""
    nxt, pos, out = dict(counters["next"]), dict(counters["pos"]), []
    for it in items:
        tab = it["tab"]
        if it["op"] == "append":
            r, row = nxt[tab], list(it["row"])
            for c in AUTO.get(tab, ""):
                if ord(c) - 65 < len(row):
                    row[ord(c) - 65] = None
            last = len(row) - 1
            out.append({"range": f"'{tab}'!A{r}:{chr(65 + last) if last < 26 else 'A' + chr(39 + last)}{r}", "values": [row]})
            nxt[tab] = r + 1
            if tab == "Positions & exits":
                pos[row[2]] = r
        elif it["match"] in pos:
            out += [{"range": f"'{tab}'!{c}{pos[it['match']]}", "values": [[v]]} for c, v in it["cells"].items()]
        else:
            out.append({"error": f"no row known for {it['match']!r} in {tab}: {it['cells']}"})
    return out, {"next": nxt, "pos": pos}


def merge_neighbours(updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Joins full rows that follow each other in one tab, so they cost one connector call."""
    merged: list[dict[str, Any]] = []
    for update in updates:
        row, before = FULL_ROWS.fullmatch(update.get("range", "")), FULL_ROWS.fullmatch(merged[-1].get("range", "")) if merged else None
        if row and before and row["tab"] == before["tab"] and row["end"] == before["end"] and int(row["first"]) == int(before["last"]) + 1:
            merged[-1] = {"range": f"{row['tab']}!A{before['first']}:{row['end']}{row['last']}", "values": merged[-1]["values"] + update["values"]}
        else:
            merged.append(update)
    return merged


def main(cmd: str) -> None:
    if cmd == "plan":
        from ops import results
        items = [json.loads(x) for x in open(QUEUE)] if os.path.exists(QUEUE) else []
        ups, counters = plan_queue(items, _load(F["rows"], None))
        new = results.sheet_rows()
        ups += results.changed(new, _load(F["synced"], {}))
        json.dump({"lines": len(items), "rows": counters, "logs": new}, open(F["pending"], "w"))
        print(json.dumps(merge_neighbours(ups), separators=(",", ":")))
    elif cmd == "done":
        p = json.load(open(F["pending"]))
        json.dump(p["rows"], open(F["rows"], "w"))
        json.dump(p["logs"], open(F["synced"], "w"))
        rest = open(QUEUE).readlines()[p["lines"]:] if os.path.exists(QUEUE) else []
        open(QUEUE, "w").writelines(rest)
        os.remove(F["pending"])
        print(f"sheet synced; {len(rest)} newer row(s) still queued")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main((sys.argv[1:] or [""])[0])
