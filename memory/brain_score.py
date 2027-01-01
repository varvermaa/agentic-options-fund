#!/usr/bin/env python3
"""Score the fund's judgment: what refused trades would have done, and which mistakes came back.

python3 fund.py brain_score follow    close refused trades that hit an exit rule today (reads quotes, places no order)
python3 fund.py brain_score summary   refusals by reason, mistakes by month and exam results
"""

import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from contracts.contract import Candidate, RefusedTrade
from memory.brain_firm import money, note, section
from storage.files import json_lines
from trading import vrp

REFUSED = "records/refused.jsonl"
MIN_FINISHED = 10
LEGS_TRADED = 4
PROCEDURAL = ("missing news", "missing search", "outside trade window", "not screened", "bad decision file")
LESSON = re.compile(r"\bL\d+\b")
CATEGORIES = (("earnings", "earnings before expiry"), ("second spread", "macro release near"), ("is before expiry", "event before expiry"),
              ("catalyst", "news risk"), ("news is missing", "missing news"),
              ("brain was not searched", "missing search"), ("news", "news"),
              ("HALT", "trading halted"), ("daily loss", "daily loss limit"), ("trade window", "outside trade window"),
              ("already holding", "already holding"), ("sector", "sector limit"), ("portfolio heat", "total risk limit"), ("one contract risks", "size limit"),
              ("not a screened candidate", "not screened"), ("schema:", "bad decision file"))


def reason_of(reasons: list[str]) -> str:
    """The lesson named, else a short category."""
    text = "; ".join(reasons)
    named = LESSON.search(text)
    return named[0] if named else next((category for word, category in CATEGORIES if word.lower() in text.lower()), "manager veto")


def refusal(c: Candidate, reasons: list[str], day: dt.date) -> RefusedTrade:
    return {"id": f"{c['ticker']}-{c['expiration']}-{c['short_strike']:g}-{c['long_strike']:g}", "date": day.isoformat(), "ticker": c["ticker"],
            "strategy": c["strategy"], "short_symbol": c["short_symbol"], "long_symbol": c["long_symbol"], "short_strike": c["short_strike"],
            "long_strike": c["long_strike"], "expiry": c["expiration"], "credit": c["credit_limit"], "reason": reason_of(reasons)}


def save(c: Candidate, reasons: list[str], day: dt.date) -> None:
    """Record one refused trade once a day, unless a procedure stopped it; never raises, so a decision is never stopped or changed."""
    try:
        from memory import standard
        row = refusal(c, reasons, day)
        if row["reason"] not in PROCEDURAL and not any((x["id"], x["date"]) == (row["id"], row["date"]) for x in json_lines(ROOT / REFUSED)):
            standard.add("refused", row)
    except Exception as e:
        print(f"refused trade not saved: {e}", file=sys.stderr)


def result_of(t: dict[str, Any], quotes: dict[str, Any], cfg: dict[str, Any]) -> float:
    """Dollars for one contract: entry at the recorded credit, exit at mids plus slippage, commissions on every leg side."""
    a, b = quotes[t["short_symbol"]], quotes[t["long_symbol"]]
    short_mid, long_mid = vrp.mid(a), vrp.mid(b)
    assert short_mid is not None and long_mid is not None
    debit = short_mid - long_mid + cfg["slippage_frac"] * (a["ask"] - a["bid"] + b["ask"] - b["bid"])
    return round((t["credit"] - debit) * 100 - LEGS_TRADED * cfg["commission_per_contract"], 2)


def follow() -> list[str]:
    from memory import standard
    from trading import desk
    cfg, today = desk.cfg_load(), dt.datetime.now(ZoneInfo("America/New_York")).date()
    path = ROOT / REFUSED
    waiting = [t for t in json_lines(path) if not t.get("closed") and t["date"] < today.isoformat()]
    if not waiting:
        return ["no refused trade to follow"]
    quotes = desk.leg_quotes(sorted({t[leg] for t in waiting for leg in ("short_symbol", "long_symbol")}))
    done: dict[tuple[str, str], dict[str, Any]] = {}
    lines = []
    for t in waiting:
        signal = vrp.exit_signal({**t, "entry_credit": t["credit"]}, quotes, today, cfg)
        if not signal:
            continue
        if any(vrp.mid(quotes.get(t[leg])) is None for leg in ("short_symbol", "long_symbol")):
            lines.append(f"{t['id']} refused {t['date']}: {signal[0]} is due but there is no quote")
            continue
        result = result_of(t, quotes, cfg)
        done[t["id"], t["date"]] = {"closed": today.isoformat(), "rule": signal[0], "result": result}
        lines.append(f"{t['id']} refused {t['date']}: {signal[0]}, result {money(result)}")
    if done:
        with standard.locked(path.parent):
            standard.write(path, "".join(json.dumps(t | done.get((t["id"], t["date"]), {})) + "\n" for t in json_lines(path)))
    return lines or [f"{len(waiting)} refused trade(s) still open"]


def table(head: str, body: list[str]) -> list[str]:
    return [head, "|---" * (head.count("|") - 1) + "|", *body]


def refusal_lines(trades: list[dict[str, Any]], linked: set[str]) -> list[str]:
    if not trades:
        return ["No refused trade recorded yet."]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in trades:
        groups[t["reason"]].append(t)
    body = []
    for reason, own in sorted(groups.items()):
        results = [t["result"] for t in own if t.get("closed")]
        won = [r for r in results if r > 0]
        saved, missed = -sum(r for r in results if r <= 0), sum(won)
        judged = "too few to judge" if len(results) < MIN_FINISHED else "refusing helped" if saved > missed else "refusing cost money"
        name = f"[[{reason}]]" if reason in linked else reason
        body.append(f"| {name} | {len(own)} | {len(results)} | {len(won)} | {money(saved + 0)} | {money(missed)} | {judged} |")
    return ["Each row shows what the trades refused for one reason would have done, at one contract after costs.", "",
            *table("| Reason | Refused | Finished | Would have won | Money saved | Money missed | Judgement |", body)]


def mistake_lines(mistakes: list[dict[str, Any]], linked: set[str]) -> list[str]:
    if not mistakes:
        return ["No mistake recorded yet."]
    months: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in mistakes:
        months[m["date"][:7]].append(m)
    counts = [f"- {month}: {sum(not m.get('warned_by') for m in own)} new, {sum(bool(m.get('warned_by')) for m in own)} repeated" for month, own in sorted(months.items())]
    each = []
    for m in sorted(mistakes, key=lambda x: (x["date"], x["id"])):
        warned = m.get("warned_by")
        each.append(f"- {m['date']}: {m['what']} " + (f"Warned by {f'[[{warned}]]' if warned in linked else warned}." if warned else "New."))
    return ["A mistake is repeated when an earlier lesson had already warned about it.", "", *counts, "", *each]


def exam_lines(experiments: list[dict[str, Any]]) -> list[str]:
    body = [f"| {x['id']} | {x['results'][-1]['run']} | {x['results'][-1]['verdict'].replace('|', '/')} |" for x in experiments
            if x["id"].startswith("brain-exam") and x.get("results")]
    return ["Each row is the latest verdict of one test of the brain.", "", *table("| Exam | Day | Verdict |", body)] if body else ["No exam result recorded yet."]


def score_note(root: Path = ROOT) -> str:
    linked = {x["id"] for x in json_lines(root / "records" / "lessons.jsonl")}
    path = root / "records" / "experiments.json"
    experiments = json.loads(path.read_text()) if path.exists() else []
    body = [*section("Refused trades", refusal_lines(json_lines(root / REFUSED), linked)),
            *section("Mistakes by month", mistake_lines(json_lines(root / "records" / "mistakes.jsonl"), linked)),
            *section("Exam results", exam_lines(experiments))]
    return note("Brain score", "score", {}, body)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["follow"]:
            print("\n".join(follow()))
        case ["summary"]:
            print(score_note())
        case _:
            sys.exit(__doc__)
