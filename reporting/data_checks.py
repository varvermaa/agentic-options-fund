#!/usr/bin/env python3
"""`python3 fund.py data_checks`: how often the market data was fresh and complete just before a new trade."""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from storage import logs
from trading import freshness


def report() -> str:
    checks = logs.read_lines(str(freshness.CHECKS_FILE))
    passed = [row for row in checks if row.get("passed")]
    ages = [row[leg] for row in passed for leg in ("short_age", "long_age") if row.get(leg) is not None]
    failed = Counter(what for row in checks if not row.get("passed") for what in row.get("missing") or [])
    counted = [row for row in checks if row.get("options_listed") and row.get("options_missing") is not None]
    on_the_lists = sum(row["options_listed"] for row in counted)
    share = f"{100 * (1 - sum(row['options_missing'] for row in counted) / on_the_lists):.1f}%" if counted else "unknown"
    lines = [f"{len(passed)} of {len(checks)} checks passed",
             f"oldest quote used in a passed check: {f'{max(ages):.1f} s' if ages else 'none'}",
             f"failed most: {', '.join(f'{what} ({count})' for what, count in failed.most_common(1)) or 'nothing'}",
             f"options that arrived: {share} of those with open contracts on the exchange's list"]
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit(__doc__)
    print(report())
