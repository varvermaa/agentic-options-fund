#!/usr/bin/env python3
"""Everything the Google Sheet needs, as exact cell ranges. The LLM only passes them to the connector.

  python3 ops/sheet.py plan    # JSON [{"range", "values"}]: one update_values call each; null = leave the cell alone
  python3 ops/sheet.py done    # after every call succeeded: moves the row counters and clears what was sent
Rows go to the next free row by number, never through append, which pushed the (auto) formulas down on 2026-12-21.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
from ops import metrics

AUTO = {"Decisions": "HWZ", "Orders & fills": "J", "Positions & exits": "RST", "Daily debrief": "CDF"}
QUEUE = os.path.join(HERE, "state", "desk", "sheet_queue.jsonl")
F = {k: os.path.join(metrics.DIR, f"sheet_{k}.json") for k in ("rows", "pending", "synced")}


def _load(p, default):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return default


def plan_queue(items, counters):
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


def main(cmd):
    if cmd == "plan":
        from ops import results
        items = [json.loads(x) for x in open(QUEUE)] if os.path.exists(QUEUE) else []
        ups, counters = plan_queue(items, _load(F["rows"], None))
        new = results.sheet_rows()
        ups += results.changed(new, _load(F["synced"], {}))
        json.dump({"lines": len(items), "rows": counters, "logs": new}, open(F["pending"], "w"))
        print(json.dumps(ups))
    elif cmd == "done":
        p = json.load(open(F["pending"]))
        json.dump(p["rows"], open(F["rows"], "w"))
        json.dump(p["logs"], open(F["synced"], "w"))
        rest = open(QUEUE).readlines()[p["lines"]:] if os.path.exists(QUEUE) else []    # rows queued since the plan stay
        open(QUEUE, "w").writelines(rest)
        os.remove(F["pending"])
        print(f"sheet synced; {len(rest)} newer row(s) still queued")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main((sys.argv[1:] or [""])[0])
