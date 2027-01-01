#!/usr/bin/env python3
"""Paper record of the Nasdaq trend rule in records/trend_days.csv; it sends no order.

python3 fund.py trend   add one row per completed trading day after the last row
"""

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from memory.brain_days import TREND_FIELDS, trend_line, write_csv
from storage.files import rows
from trading import alpaca
from trading.trend_rule import completed_closes, new_days

DAYS_FILE = ROOT / "records" / "trend_days.csv"


def main() -> None:
    saved = rows(DAYS_FILE)
    if not saved or saved[-1]["ended"] != "yes":
        now = dt.datetime.now(alpaca.ET)
        try:
            added = new_days(saved, completed_closes("QQQ", now), completed_closes("TQQQ", now))
        except (ValueError, OSError, alpaca.AlpacaError) as e:
            sys.exit(f"trend: nothing written: {e}")
        if added:
            saved = [*saved, *added]
            write_csv(DAYS_FILE, TREND_FIELDS, saved)
    print(f"trend {saved[-1]['date']}: {trend_line(saved[-1])}" if saved else "trend: no completed day yet")


if __name__ == "__main__":
    main()
