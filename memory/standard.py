#!/usr/bin/env python3
"""One fixed form for every record file, and the only way to add to them.

python3 fund.py standard add <idea|lesson|work|experiment|strategy|event|mistake|refused> <file>   a strategy file is {"<key>": {record}}
python3 fund.py standard replace <kind> <file>   save over the record with the same id (a strategy: the same key)
python3 fund.py standard check   print every badly formed record
python3 fund.py standard tidy    fix form only: key order, outer spaces, dates with a time
"""

import fcntl
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from contracts.contract import EarningsDate, Event, EventCalendar, Experiment, Idea, Lesson, Mistake, RefusedTrade, StrategyRecord, WorkResult
from contracts.validate import read_answer, record_faults, standard, strict_json
from memory.brain import broken_rules, proof_links
from storage.files import json_lines


class Kind(NamedTuple):
    file: str
    contract: Any
    unique: tuple[str, ...]


KINDS = {
    "idea": Kind("records/ideas.jsonl", Idea, ("id",)),
    "lesson": Kind("records/lessons.jsonl", Lesson, ("id",)),
    "work": Kind("records/ledger.jsonl", WorkResult, ()),
    "experiment": Kind("records/experiments.json", Experiment, ("id",)),
    "strategy": Kind("records/strategies.json", StrategyRecord, ("name",)),
    "event": Kind("config/events.json", Event, ("ticker", "date", "kind")),
    "mistake": Kind("records/mistakes.jsonl", Mistake, ("id",)),
    "refused": Kind("records/refused.jsonl", RefusedTrade, ("date", "id")),
}
type Entry = tuple[str, Any, Any]


@contextmanager
def locked(folder: Path) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def write(path: Path, text: str) -> None:
    """Replace the file in one step, so a reader never sees half of it."""
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    draft.write_text(text)
    os.replace(draft, path)


def read(path: Path) -> Any:
    if path.suffix != ".jsonl":
        return strict_json(path.read_text())
    rows = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        try:
            rows.append(strict_json(line))
        except ValueError as broken:
            raise ValueError(f"line {number}: {broken}") from None
    return rows


def render(path: Path, document: Any) -> str:
    return "".join(json.dumps(row) + "\n" for row in document) if path.suffix == ".jsonl" else json.dumps(document, indent=1)


def label(record: Any, position: str) -> str:
    name = record.get("id") if isinstance(record, dict) else None
    return name if isinstance(name, str) and name else position


def entries(kind: Kind, document: Any) -> list[Entry]:
    """Every record in one file as (name, contract, record)."""
    if kind.contract is EventCalendar or kind.contract is Event:
        if not isinstance(document, dict) or not isinstance(document.get("events"), list) or not isinstance(document.get("earnings"), dict):
            raise ValueError("needs an 'events' list and an 'earnings' object")
        return [("calendar", EventCalendar, {**document, "events": []}), *[(f"event {n}", Event, x) for n, x in enumerate(document["events"], 1)],
                *[(f"earnings {ticker}", EarningsDate, x) for ticker, x in document["earnings"].items()]]
    wanted = dict if kind.contract is StrategyRecord else list
    if not isinstance(document, wanted):
        raise ValueError(f"is not a JSON {'object' if wanted is dict else 'list'}")
    if isinstance(document, dict):
        return [(key, kind.contract, x) for key, x in document.items()]
    position = "line" if kind.file.endswith(".jsonl") else "item"
    return [(label(x, f"{position} {n}"), kind.contract, x) for n, x in enumerate(document, 1)]


def tidied(kind: Kind, document: Any) -> Any:
    if kind.contract is Event:
        calendar = standard(document, EventCalendar)
        return {**calendar, "earnings": {ticker: standard(x, EarningsDate) for ticker, x in calendar["earnings"].items()}}
    if isinstance(document, dict):
        return {key: standard(x, kind.contract) for key, x in document.items()}
    return [standard(x, kind.contract) for x in document]


def identity(kind: Kind, record: Any) -> str:
    return " ".join(str(record.get(k)) for k in kind.unique) if kind.unique and isinstance(record, dict) else ""


def warning_faults(root: Path, mistake: Any) -> list[str]:
    """A lesson only warned about a mistake when it was recorded before the mistake's day."""
    named = mistake.get("warned_by")
    if not named or any(x["id"] == named and x["date"] < str(mistake.get("date")) for x in json_lines(root / KINDS["lesson"].file)):
        return []
    return [f"'warned_by' must be a lesson dated before the mistake: {named}"]


def file_problems(root: Path, kind: Kind) -> list[str]:
    path = root / kind.file
    if not path.exists():
        return []
    try:
        found_entries = entries(kind, read(path))
    except ValueError as broken:
        return [f"{kind.file}, whole file: {broken}"]
    found, seen = [], set()
    for name, contract, record in found_entries:
        tidy = standard(record, contract)
        problems = record_faults(tidy, contract)
        if contract is Mistake and not problems:
            problems = warning_faults(root, tidy)
        if json.dumps(tidy) != json.dumps(record):
            problems.append("not in standard form: python3 fund.py standard tidy")
        used = identity(kind, record) if contract is kind.contract else ""
        if used and used in seen:
            problems.append(f"{' and '.join(kind.unique)} already used: {used}")
        seen.add(used)
        found += [f"{kind.file}, {name}: {problem}" for problem in problems]
    return found


def record_problems(root: Path = ROOT) -> list[str]:
    """One line for each badly formed record in every record file."""
    return [p for kind in KINDS.values() for p in file_problems(root, kind)]


def tidy_files(root: Path = ROOT) -> list[str]:
    changed = []
    for kind in KINDS.values():
        path = root / kind.file
        if not path.exists():
            continue
        with locked(path.parent):
            try:
                document = read(path)
                entries(kind, document)
            except ValueError:
                continue
            text = render(path, tidied(kind, document))
            if text != path.read_text():
                write(path, text)
                changed.append(kind.file)
    return changed


def add(kind_name: str, record: Any, key: str = "", replace: bool = False) -> None:
    """Tidy, check and save one record; raises ValueError and saves nothing when anything needs guessing."""
    kind = KINDS[kind_name]
    path = ROOT / kind.file
    record = standard(record, kind.contract)
    problems = record_faults(record, kind.contract)
    if kind.contract is Lesson and not problems and not record.get("retired"):
        problems = broken_rules(record, proof_links(ROOT, {}))
    if kind.contract is Mistake and not problems:
        problems = warning_faults(ROOT, record)
    if problems:
        raise ValueError("; ".join(problems))
    with locked(path.parent):
        empty: Any = {} if kind.contract is StrategyRecord else []
        document = read(path) if path.exists() else empty
        rows = document["events"] if kind.contract is Event else list(document.values()) if isinstance(document, dict) else document
        used = identity(kind, record)
        if replace and not (key in document if kind.contract is StrategyRecord else used and any(identity(kind, x) == used for x in rows)):
            raise ValueError(f"nothing to replace: {key or used or kind_name}")
        if replace and kind.contract is StrategyRecord:
            rows = [x for k, x in document.items() if k != key]
        if used and (not replace or kind.contract is StrategyRecord) and any(identity(kind, x) == used for x in rows):
            raise ValueError(f"{' and '.join(kind.unique)} already used: {used}")
        if kind.contract is StrategyRecord:
            if not replace and (not key.strip() or key in document):
                raise ValueError(f"strategy key already used or empty: {key!r}")
            document[key] = record
        elif replace:
            at = next(i for i, x in enumerate(rows) if identity(kind, x) == used)
            rows[at] = record
        else:
            rows.append(record)
        if path.suffix != ".jsonl":
            write(path, render(path, document))
            return
        lines = path.read_bytes().splitlines(keepends=True) if path.exists() else []
        if replace:
            lines[at] = json.dumps(record).encode() + lines[at][len(lines[at].rstrip(b"\r\n")):]
        else:
            lines += [b"\n"] if lines and not lines[-1].endswith(b"\n") else []
            lines.append(json.dumps(record).encode() + b"\n")
        write(path, b"".join(lines).decode())


def add_answer(kind_name: str, text: str, replace: bool = False) -> None:
    answer = read_answer(text)
    if kind_name != "strategy":
        add(kind_name, answer, replace=replace)
        return
    if len(answer) != 1:
        raise ValueError('a strategy is written as {"<key>": {record}}')
    (key, record), = answer.items()
    add(kind_name, record, key.strip(), replace)


def main(arguments: list[str]) -> None:
    match arguments:
        case [("add" | "replace") as action, kind, file] if kind in KINDS:
            add_answer(kind, Path(file).read_text(), action == "replace")
            print(f"saved to {KINDS[kind].file}")
        case ["check"]:
            failures = record_problems()
            print("\n".join(failures) or "records: all in standard form")
            sys.exit(bool(failures))
        case ["tidy"]:
            print("\n".join(f"tidied {file}" for file in tidy_files()) or "nothing to tidy")
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ValueError as problem:
        sys.exit(f"rejected: {problem}")
