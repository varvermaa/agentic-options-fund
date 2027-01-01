#!/usr/bin/env python3
"""Everything a seat or a rule question needs, printed from the code itself.

python3 ops/brief.py <seat>           its judgment calls, code, rules, open lessons and last results
python3 ops/brief.py rule <id>        the source code of a rule, e.g. D4 or R9-R13
python3 ops/brief.py agents           rewrite the headers of .claude/agents/*.md from antpaper/firm.py and ops/scorecard.json
"""

import ast
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from antpaper.firm import PORTFOLIO_MANAGER, RULES, SEATS, file_of_rule

AGENTS = ROOT / ".claude" / "agents"
RECENT_RESULTS = 3
NEW_LESSONS_AFTER = "2026-12-31"
READ_TOOLS = ("Read", "Grep", "Glob")


def records(name: str) -> list[dict[str, Any]]:
    path = ROOT / "records" / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def lesson_status(lesson: Mapping[str, Any]) -> str:
    """The saved status; without one, a new lesson is on trial and an older one trusted."""
    return lesson.get("status") or ("trial" if lesson["date"] > NEW_LESSONS_AFTER else "trusted")


def hidden_lesson(lesson: Mapping[str, Any]) -> bool:
    return bool(lesson.get("retired")) or lesson_status(lesson) == "trial"


def lessons_no_code_enforces(seat: str) -> list[str]:
    return [row["lesson"] for row in records("lessons") if seat in row["seats"] and not row["enforced_by"] and not hidden_lesson(row)]


def last_results(seat: str) -> list[str]:
    own = [row for row in records("ledger") if row["seat"] == seat][-RECENT_RESULTS:]
    return [f"{row['date']} {row['task']} -> {row['outcome']} | next time: {row['next_time']}" for row in own]


def schema_type(name: str) -> str:
    found = re.search(rf"^type {name} \{{.*?^\}}", (ROOT / "schema.graphql").read_text(), re.S | re.M)
    assert found, name
    return found.group()


def judgment(seat: str) -> str:
    path = ROOT / "CLAUDE.md" if seat == PORTFOLIO_MANAGER else AGENTS / f"{seat}.md"
    return path.read_text().split("\n---\n", 1)[-1].strip()


def brief(seat: str) -> str:
    owned = SEATS[seat].owns
    rules = [f"{rule}: {place}" for rule, place in RULES.items() if any(place.startswith(prefix) for prefix in owned)]
    sections = {
        "JOB": [SEATS[seat].job],
        "YOUR JUDGMENT CALLS": [judgment(seat)],
        "YOUR CODE": list(owned),
        "RULES YOU OWN (python3 ops/brief.py rule <id>)": rules,
        "MARKET LOOKUPS": ["python3 ops/market.py account | positions | orders | quote <SYMBOL> | news <TICKER>"] if SEATS[seat].has_shell else [],
        "LESSONS NO CODE ENFORCES YET": lessons_no_code_enforces(seat),
        "YOUR LAST RESULTS": last_results(seat),
    }
    return "\n\n".join(f"## {title}\n" + "\n".join(lines) for title, lines in sections.items() if lines)


def rule_source(rule: str) -> str:
    known = next((r for r in RULES if rule in rule_ids(r)), None)
    if known is None:
        raise SystemExit(f"unknown rule {rule}; known: {', '.join(RULES)}")
    source = (ROOT / file_of_rule(known)).read_text()
    function = RULES[known].split(":")[1]
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == function)
    return f"{RULES[known]}\n{ast.get_source_segment(source, node)}"


def rule_ids(group: str) -> set[str]:
    first, _, last = group.partition("-")
    return {group} | {f"{first[0]}{n}" for n in range(int(first[1:]), int((last or first)[1:]) + 1)}


def agent_header(seat: str, level: str) -> str:
    spec, (model, effort) = SEATS[seat], level.split(":")
    shell = ("Bash", "Edit", "Write") if spec.edits_code else ("Bash",) if spec.has_shell else ()
    web = ("WebSearch", "WebFetch") if seat == "event-analyst" else ()
    tools = ", ".join((*READ_TOOLS, *shell, *web, *spec.connector_tools))
    return f"---\nname: {seat}\ndescription: {spec.job}.\nmodel: {model}\neffort: {effort}\ntools: {tools}\n---\n"


def expected_agent_file(seat: str) -> str:
    level = json.loads((ROOT / "ops" / "scorecard.json").read_text())["seats"][seat]["level"]
    return agent_header(seat, level) + judgment(seat) + "\n"


def stale_agent_files() -> list[str]:
    return [f".claude/agents/{seat}.md" for seat in SEATS if seat != PORTFOLIO_MANAGER and (AGENTS / f"{seat}.md").read_text() != expected_agent_file(seat)]


def write_agent_files() -> None:
    for seat in SEATS:
        if seat != PORTFOLIO_MANAGER:
            (AGENTS / f"{seat}.md").write_text(expected_agent_file(seat))


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["agents"]:
            write_agent_files()
        case ["rule", rule]:
            print(rule_source(rule))
        case [seat] if seat in SEATS:
            print(brief(seat))
        case _:
            sys.exit(__doc__)
