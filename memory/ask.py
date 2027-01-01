#!/usr/bin/env python3
"""Looks up only what a task needs, in the private records on this machine.

python3 fund.py ask find <agent> <topic>      at most 8 note titles
python3 fund.py ask read <agent> <title>      that note, at most 400 words
python3 fund.py ask lessons <agent>           the agent's lessons and the shared ones
python3 fund.py ask rows <table> [field=value]...   at most 10 rows, newest first
"""
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config.firm import SEATS
from memory import brain, brain_firm, learnings
from reporting import fund_tables
from storage.lessons import hidden_lesson

TITLES, NOTE_WORDS, ROWS = 8, 400, 10
NEWEST_BY = ("filled_at", "time", "date", "read_on", "opened", "registered", "run")
ONLY_ON_AWS = ("fund-alerts", "fund-bills")
NOTHING = "Nothing yet: there are no records on this machine."
type Row = dict[str, Any]


def notes_of(agent: str) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """(the notes the agent may read, every note's text)."""
    files = brain.build(ROOT)
    return brain_firm.visible_notes(files, set(), agent), files


def find(agent: str, words: list[str]) -> list[str]:
    notes, files = notes_of(agent)
    hidden = {x["id"] for x in brain.load(ROOT).all_lessons if hidden_lesson(x)}
    shown = {title: note for title, note in notes.items() if title not in hidden}
    return brain_firm.ranked(shown, brain_firm.scorer(shown, files, words))[:TITLES] or ["Nothing found."]


def read(agent: str, title: str) -> list[str]:
    notes, _ = notes_of(agent)
    body = next((text for name, (_, text) in notes.items() if name.lower() == title.lower()), None)
    if body is None:
        sys.exit(f"no note {title!r} that {agent} may read; see: python3 fund.py ask find {agent} <topic>")
    lines, left = [], NOTE_WORDS
    for line in body.splitlines():
        words = line.split()[:left]
        left -= len(words)
        lines += [" ".join(words)] if words else []
    return lines


def lessons(agent: str) -> list[str]:
    current = [row for row in fund_tables.lesson_rows() if row["agent"] in (agent, "all") and row["status"] != "retired"]
    return [f"{row['lesson_id']} ({row['status']}): {row['lesson']}" for row in current] or ["No lessons."]


def rows_of(table: str) -> list[Row]:
    """The broker is read only for the tables made from it."""
    if table in ONLY_ON_AWS:
        return []
    local = {"fund-decisions": fund_tables.decisions, "fund-lessons": fund_tables.lesson_rows, "fund-backtests": lambda: fund_tables.experiments()[0],
             "fund-experiments": lambda: fund_tables.experiments()[1], "fund-paper-trades": lambda: fund_tables.record_rows("paper_trades"),
             "fund-missed": lambda: fund_tables.record_rows("missed")}
    if table in local:
        return local[table]()
    try:
        return fund_tables.gather()[0][table]
    except Exception as problem:
        sys.exit(f"{table} cannot be read here: {type(problem).__name__}")


def rows(table: str, filters: list[str]) -> list[str]:
    name = f"fund-{table.removeprefix('fund-')}"
    if name not in fund_tables.TABLES:
        sys.exit(f"unknown table {table}; tables: {', '.join(t.removeprefix('fund-') for t in fund_tables.TABLES)}")
    wanted = dict(f.split("=", 1) for f in filters if "=" in f)
    if len(wanted) != len(filters):
        sys.exit("a filter is written field=value")
    if not learnings.files(ROOT):
        return [NOTHING]
    matching = [row for row in rows_of(name) if all(str(row.get(field)) == value for field, value in wanted.items())]
    newest = sorted(matching, key=lambda row: str(next((row[k] for k in NEWEST_BY if row.get(k)), "")), reverse=True)[:ROWS]
    return [json.dumps({k: v for k, v in row.items() if k not in ("order_id", "opened_by")}) for row in newest] or ["No matching rows."]


def main(arguments: list[str]) -> None:
    match arguments:
        case ["find" | "read" | "lessons" as request, agent, *_] if agent not in SEATS:
            sys.exit(f"unknown agent {agent} for {request}; agents: {', '.join(SEATS)}")
        case ["find" | "read" | "lessons", _, *words] if (arguments[0] == "lessons") != bool(words) and not learnings.files(ROOT):
            print(NOTHING)
        case ["find", agent, *words] if words:
            print("\n".join(find(agent, words)))
        case ["read", agent, *words] if words:
            print("\n".join(read(agent, " ".join(words))))
        case ["lessons", agent]:
            print("\n".join(lessons(agent)))
        case ["rows", table, *filters]:
            print("\n".join(rows(table, filters)))
        case _:
            sys.exit("usage: python3 fund.py ask find <agent> <topic> | read <agent> <title> | lessons <agent> | rows <table> [field=value]")


if __name__ == "__main__":
    main(sys.argv[1:])
