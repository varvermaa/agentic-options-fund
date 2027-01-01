#!/usr/bin/env python3
"""Runs the desk's ping, execute and debrief, handing it the memory and reports that trading may not import."""
import datetime as dt
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from memory import brain_score
from trading import desk, snapshots


def tbill_pct(today: dt.date) -> float:
    from reporting import results
    return results.tbill_pct(today)


def guardrails(cfg: dict[str, Any], today: dt.date, check_data: bool) -> list[str]:
    from reporting import metrics, results
    bad = metrics.breaches(today)
    bad += snapshots.check(today, [u["symbol"] for u in cfg["universe"]]) if check_data else []
    return bad + [f"{r['trade']} broke {', '.join(r['broken'])}" for r in results.rule_rows(cfg) if r["broken"]]


if __name__ == "__main__":
    desk.main(desk.Outside(brain_score.save, tbill_pct, guardrails))
