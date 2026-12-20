#!/usr/bin/env python3
"""Write the client dashboard's dataset documents after the daily upload (dashboard 749281c5-ff70-4ddd-afb2-0a6a74c3a8be).

  python3 ops/dashboard_data.py                       # 1. rebuild out/dashboard/*.json
  (upload those files with upload_asset)              # 2. each upload gives a /_blob/<id> url
  python3 ops/dashboard_docs.py fund_daily=/_blob/.. fund_summary=/_blob/.. ...   # 3. writes out/dashboard/ds_<id>.json
  (db_write_files: op set, path datasets/<id>, ifVersion = the document's current version)   # 4.
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "out", "dashboard")
DATASETS = {
    "fund_daily": ("Fund value by trading day", "Alpaca paper account equity at each day's close, with the same $100,000 in T-bills."),
    "fund_summary": ("Fund headline numbers", "Latest fund value, profit, T-bill comparison, risk and trade counts."),
    "sleeves": ("Sleeves", "Capital, value and latest action of the SPY, ANT and T-bill sleeves."),
    "trades": ("Every trade", "Each option trade the sleeves opened, with strikes, risk and result."),
    "test_trades": ("Client test trades", "Test orders the client asked for, kept apart from the sleeves."),
    "team_log": ("Team room", "What each seat said in the latest team meetings (meetings/*.json)."),
}


def main(pairs):
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    for p in pairs:
        k, url = p.split("=", 1)
        title, desc = DATASETS[k]
        doc = {"title": title, "description": desc, "source": {"kind": "file", "url": url, "name": f"{k}.json", "format": "json"},
               "updated": {"at": now, "by": "DUET_FIN daily run (ops/dashboard_data.py)"},
               "schedule": "Rebuilt and uploaded after each trading day's 3:40 pm ET run", "staleAfterHours": 96}
        with open(os.path.join(OUT, f"ds_{k}.json"), "w") as f:
            json.dump(doc, f)
        print(f"out/dashboard/ds_{k}.json")


if __name__ == "__main__":
    main(sys.argv[1:])
