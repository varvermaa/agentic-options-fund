"""The brain's notes on the fund itself (money, agents, ideas) and recall."""

import csv
import itertools
import json
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from antpaper import firm
from ops import brief

RECALL_WORDS, MATCH_WORDS, LINKED_WORDS, LINKED_PER_MATCH = 400, 60, 30, 2
LINK = re.compile(r"\[\[([^\]|]+)")


def note(title: str, tag: str, properties: dict[str, str | int], body: list[str]) -> str:
    head = ["---", "tags:", f"  - {tag}", *[f"{k}: {json.dumps(v) if isinstance(v, str) and k != 'verdict' else v}" for k, v in properties.items()], "---", ""]
    return "\n".join([*head, f"# {title}", "", *body]).rstrip() + "\n"


def section(heading: str, lines: list[str]) -> list[str]:
    return [f"## {heading}", "", *lines, ""] if lines else []


def rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def json_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def clip(text: str, words: int) -> str:
    parts = text.split()
    return " ".join(parts[:words]) + ("..." if len(parts) > words else "")


def money(amount: float | str) -> str:
    value = float(amount)
    return f"{'-' if value < 0 else ''}${abs(value):,.0f}" if value == round(value) else f"{'-' if value < 0 else ''}${abs(value):,.2f}"


def sizing(rule: Mapping[str, Any]) -> str:
    top = rule["tiers"][-1]
    return (f"Trade size is earned: {rule['probation_risk_frac']:.0%} of the fund at first, up to {top['risk_frac']:.0%} after {top['min_trades']} closed trades. "
            f"Needs {rule['min_win_rate']:.0%} won and a profit factor (dollars won per dollar lost) of {rule['min_profit_factor']}. "
            f"{rule['demote_after_losses']} losses in the last {rule['demote_window']} step it down.")


LIMIT_TEXT: Mapping[str, Callable[[Any], str]] = {
    "risk_per_trade_frac": lambda v: f"Most at risk in one trade: {v:.0%} of the fund.",
    "max_heat_frac": lambda v: f"Most at risk in all open trades together: {v:.0%} of the fund.",
    "max_positions_per_sector": lambda v: f"Most open trades in one sector: {v}.",
    "min_iv_rv_spread": lambda v: f"Sell options only when their priced-in swing is at least {v * 100:.0f} points above the stock's recent swing.",
    "require_support": lambda v: f"The sold strike must be outside the last 20 days' price range: {'yes' if v else 'no'}.",
    "take_profit_frac": lambda v: f"Take profit once {v:.0%} of the money received is earned.",
    "stop_loss_mult": lambda v: f"Stop loss once the loss is {v} times the money received.",
    "exit_dte": lambda v: f"Close every spread {v} days before it expires.",
    "earned_sizing": sizing,
}


def client_limits() -> list[str]:
    import run_desk
    agreed = [LIMIT_TEXT.get(name, lambda v, n=name: f"{n}: {json.dumps(v)}")(value) for name, value in firm.LIMITS_ONLY_THE_CLIENT_CHANGES.items()]
    fixed = [f"Most the fund may have at risk: {money(firm.MAX_FUND_LOSS_AT_RISK)}.",
             f"No new trades for the day after a {firm.MAX_DAILY_LOSS_FRAC:.0%} daily loss.",
             f"All new trades stop if the fund falls {run_desk.DRAWDOWN_HALT:.0%} below {money(run_desk.START_EQUITY)}.",
             f"Weekly cost set aside: {money(firm.WEEKLY_COST_STEP)} in the week of {firm.FIRST_COST_WEEK}, "
             f"then {money(firm.WEEKLY_COST_STEP)} more each week."]
    return [f"- {line}" for line in [*fixed, *agreed]]


def fund_note(root: Path) -> str:
    from ops import results
    days = rows(root / "records" / "fund_days.csv")
    if not days:
        money_lines = ["No day saved yet: run `python3 ops/brain.py save-day`."]
        positions, paused = [], []
    else:
        d = days[-1]
        value = float(d["value"])
        money_lines = [f"As of {d['date']}.", "",
                       f"- Fund value: {money(value)}",
                       f"- Spendable money: {money(d['spendable'])}",
                       f"- Set aside in the cost fund ({firm.COST_FUND}, short government bills): {money(value - float(d['spendable']))}",
                       f"- Costs paid so far (all cost fund purchases): {money(d['costs_paid'])}",
                       f"- Result since start ({results.START_DAY}, {money(results.START_EQUITY)}): {money(value - results.START_EQUITY)}",
                       f"- Closed option trades: {d['closed_trades']}, total result {money(d['closed_result'])}"]
        positions = [f"- {p}" for p in d["positions"].split("; ") if p] or ["None."]
        paused = [f"Paused: {d['paused']}." if d["paused"] else "Nothing is paused."]
    state = [*section("Open positions", positions), *section("Is trading paused?", paused)]
    body = ["How this brain works: [[Brain]]", "", *money_lines, "", *state, *section("Client limits", client_limits())]
    return note("Fund", "fund", {}, body)


def lesson_home(lesson: Mapping[str, Any]) -> str | None:
    """The one agent besides the manager the lesson applies to, or None for the shared set."""
    own = [s for s in lesson["seats"] if s in firm.SEATS and s != firm.PORTFOLIO_MANAGER]
    return own[0] if len(own) == 1 else None


def lesson_file(lesson: Mapping[str, Any]) -> str:
    home = lesson_home(lesson)
    return f"Agents/{home}/{lesson['id']}.md" if home else f"Lessons/{lesson['id']}.md"


def lesson_lines(lessons: list[dict[str, Any]], linked: bool) -> list[str]:
    return [f"- {f'[[{x['id']}]]' if linked else x['id']}: {x['lesson']}" + (f" Retired: {x['retired']}" if x.get("retired") else "") for x in lessons]


def work_note(seat: str) -> str:
    own = [r for r in brief.records("ledger") if r["seat"] == seat]
    lines = [f"- [[{r['date']}]] {clip(r['task'], 18)} -> {clip(r['outcome'], 20)} Next time: {clip(r['next_time'], 30)}" for r in own]
    return note(f"{seat} work", "work", {}, lines or ["No work recorded."])


def source_name(title: str, taken: set[str]) -> str:
    """A safe file name no other note has, ignoring case as Obsidian does."""
    safe = " ".join(re.sub(r'[\[\]#^|\\/:*?"<>]', " ", title).split()).strip(". ")[:100] or "source"
    names = itertools.chain([safe, f"{safe} source"], (f"{safe} source {n}" for n in itertools.count(2)))
    return next(name for name in names if name.lower() not in taken)


def agent_note(seat: str, lessons: list[dict[str, Any]]) -> str:
    info, manager = firm.SEATS[seat], seat == firm.PORTFOLIO_MANAGER
    shared = [x for x in lessons if lesson_home(x) is None and (manager or seat in x["seats"])]
    own = shared if manager else [x for x in lessons if lesson_home(x) == seat]
    team = [f"- [[{s}]]: {v.job}." for s, v in firm.SEATS.items() if s != seat] if manager else []
    def listed(wanted: Callable[[dict[str, Any]], Any]) -> list[str]:
        return lesson_lines([x for x in own if wanted(x)], True) + ([] if manager else lesson_lines([x for x in shared if wanted(x)], False))

    body = [f"Job: {info.job}.", "", *([] if manager else [f"Reports to [[{firm.PORTFOLIO_MANAGER}]].", ""]), f"Work memory: [[{seat} work]]", "",
            *section("Agents", team), *section("Owns", [f"- `{f}`" for f in info.owns] or ["No files."]),
            *section("Shared lessons" if manager else "Active lessons", lesson_lines([x for x in own if not brief.hidden_lesson(x)], True) or ["None."]),
            *section("From the manager", [] if manager else lesson_lines([x for x in shared if not brief.hidden_lesson(x)], False)),
            *section("On trial", listed(lambda x: brief.lesson_status(x) == "trial" and not x.get("retired"))),
            *section("Retired lessons", listed(lambda x: x.get("retired")) or ["None."])]
    return note(seat, "agent", {}, body)


def firm_canvas() -> str:
    """The manager on top and every other agent in one row below, joined by arrows."""
    team = [s for s in firm.SEATS if s != firm.PORTFOLIO_MANAGER]
    width, height, step = 280, 100, 320

    def node(seat: str, x: int, y: int, color: str) -> dict[str, Any]:
        return {"id": seat, "type": "file", "file": f"Agents/{seat}/{seat}.md", "x": x, "y": y, "width": width, "height": height, "color": color}

    nodes = [node(firm.PORTFOLIO_MANAGER, step * (len(team) - 1) // 2, 0, "6"), *[node(s, step * i, 360, "5") for i, s in enumerate(team)]]
    edges = [{"id": f"to-{s}", "fromNode": firm.PORTFOLIO_MANAGER, "fromSide": "bottom", "toNode": s, "toSide": "top"} for s in team]
    return json.dumps({"nodes": nodes, "edges": edges}, indent=1) + "\n"


def paper(source: Mapping[str, str]) -> bool:
    return not source["title"].startswith("client question")


def source_key(source: Mapping[str, str]) -> str:
    return source["url"] or source["title"].lower()


def idea_note(idea: dict[str, Any], strategies: Mapping[str, Mapping[str, str]], names: Mapping[str, str]) -> str:
    body = [f"- Status: **{idea['status']}**", f"- Claim: {idea['claim']}", f"- Rule: {idea['rule']}"]
    body += [f"- Source ({x['read']}): " + (f"[[{names[source_key(x)]}]]" if paper(x) else x["title"]) for x in idea["sources"]]
    body += [f"- Note: {idea['note']}"] if idea.get("note") else []
    body += [f"- Day: [[{idea['date']}]]"]
    if idea["id"] in strategies:
        body += ["", f"Strategy: [[{strategies[idea['id']]['name']}]]"]
    return note(idea["id"], "idea", {"status": idea["status"]}, body)


def idea_file(key: str, strategies: Mapping[str, Mapping[str, str]]) -> str:
    """A name no strategy note shares, since Obsidian ignores case when it follows a link."""
    taken = {s["name"].lower() for s in strategies.values()}
    return f"Ideas/{key} idea.md" if key.lower() in taken else f"Ideas/{key}.md"


def idea_notes(root: Path, strategies: Mapping[str, Mapping[str, str]], others: Iterable[str]) -> dict[str, str]:
    """One note per idea, and one per article or paper behind them, shared by address or else title."""
    ideas = json_lines(root / "records" / "ideas.jsonl")
    taken = {Path(f).stem.lower() for f in [*others, *[idea_file(x["id"], strategies) for x in ideas]]}
    found: dict[str, list[tuple[dict[str, Any], dict[str, str]]]] = {}
    for idea in ideas:
        for source in filter(paper, idea["sources"]):
            found.setdefault(source_key(source), []).append((idea, source))
    names, files = {}, {}
    for key, uses in found.items():
        first = uses[0][1]
        name = names[key] = source_name(first["title"], taken)
        taken.add(name.lower())
        read = "; ".join(dict.fromkeys(source["read"] for _, source in uses))
        claims = [f"- {idea['claim']} ([[{Path(idea_file(idea['id'], strategies)).stem}]])" for idea, _ in uses]
        body = [f"- Address: {first['url'] or 'none recorded'}", f"- How much was read: {read}", "", *section("Claims and ideas", claims)]
        files[f"Sources/{name}.md"] = note(first["title"], "source", {}, body)
    return files | {idea_file(x["id"], strategies): idea_note(x, strategies, names) for x in ideas}


def firm_notes(root: Path, lessons: list[dict[str, Any]]) -> dict[str, str]:
    files = {"Fund.md": fund_note(root)}
    files |= {f"Agents/{seat}/{seat}.md": agent_note(seat, lessons) for seat in firm.SEATS}
    files |= {f"Agents/{seat}/{seat} work.md": work_note(seat) for seat in firm.SEATS}
    files["Firm.canvas"] = firm_canvas()
    return files


def readable(text: str, hidden: set[str]) -> str:
    """A note without its properties, markup, hidden lessons and title."""
    body = text.split("\n---\n", 1)[-1]
    body = re.sub(r"^## (?:Retired lessons|On trial)$.*?(?=^## |\Z)", "", body, flags=re.S | re.M)
    lines = [re.sub(r"^(#+ |> (\[!\w+\] )?)", "", line) for line in body.strip().splitlines()[1:] if not line.startswith("|---")]
    return "\n".join(line for line in lines if line and not hidden & set(LINK.findall(line)))


def visible_notes(files: Mapping[str, str], hidden: set[str], seat: str | None = None) -> dict[str, tuple[str, str]]:
    """Title to (path, readable text) of every note a seat may read; never another agent's folder."""
    others: set[str] = set()
    seen = {}
    for path, text in files.items():
        parts = Path(path).parts
        private = seat is not None and parts[0] == "Agents" and parts[1] != seat
        if private and parts[1] != firm.PORTFOLIO_MANAGER:
            others.add(Path(path).stem)
        if path.endswith(".md") and path not in ("Home.md", "Brain.md") and Path(path).stem not in hidden and not private:
            seen[Path(path).stem] = (path, text)
    return {title: (path, readable(text, hidden | others)) for title, (path, text) in seen.items()}


def scorer(notes: Mapping[str, tuple[str, str]], files: Mapping[str, str], words: list[str]) -> Callable[[str], tuple[int, float, int]]:
    """How well a note matches the words: how many matched, then the weight, then the shorter note."""
    stems = {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in (word.lower() for word in words)}

    def score(title: str) -> tuple[int, float, int]:
        path, body = notes[title]
        found = [(len(re.findall(rf"\b{re.escape(s)}", title.lower())), len(re.findall(rf"\b{re.escape(s)}", body.lower()))) for s in stems]
        matched, size = sum(any(n) for n in found), len(body.split())
        lesson, day = "\n  - lesson\n" in files[path], path.startswith("Days/")
        weight = 3 * sum(bool(named) for named, _ in found) + 20 * sum(min(n, 5) for _, n in found) / (size + 20) + 6 * lesson - 2 * day
        return matched, weight if matched else 0, -size

    return score


def ranked(titles: Iterable[str], score: Callable[[str], tuple[int, float, int]]) -> list[str]:
    """The titles that match at least two words, or the most any note matches, best first."""
    least = min(2, max((score(t)[0] for t in titles), default=0))
    return sorted((t for t in titles if score(t)[0] >= max(least, 1)), key=score, reverse=True)


def recall(files: Mapping[str, str], words: list[str], hidden: set[str], due: Mapping[str, str], seat: str | None = None, opening: str = "") -> str:
    """The best matching notes, each followed by the notes it links to, within the word budget."""
    def marked(line: str) -> str:
        return f"(due for retest) {line}" if any(f"[[{key}]]" in line or text in line for key, text in due.items()) else line

    notes = {title: (path, "\n".join(map(marked, body.splitlines()))) for title, (path, body) in visible_notes(files, hidden, seat).items()}
    score = scorer(notes, files, words)
    out: list[str] = []
    shown: set[str] = set()
    left = RECALL_WORDS - len(opening.split())

    def show(title: str, limit: int) -> None:
        nonlocal left
        take = min(limit, left - 3)
        if title in shown or take < 1:
            return
        shown.add(title)
        path, body = notes[title]
        text = f"== {path.removesuffix('.md')}\n"
        used = len(text.split())
        for line in body.splitlines():
            parts = line.split()[:max(0, take - used + 2)]
            text += " ".join(parts) + "\n" if parts else ""
            used += len(parts)
        left -= len(text.split())
        out.append(text)

    for title in ranked(notes, score):
        show(title, MATCH_WORDS)
        for linked in sorted({x for x in LINK.findall(notes[title][1]) if x in notes} - shown, key=lambda x: (score(x), x), reverse=True)[:LINKED_PER_MATCH]:
            show(linked, LINKED_WORDS)
    return (opening + "".join(out)).rstrip() or "Nothing found."
