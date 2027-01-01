"""The brain's memory over time: the saved records, one note per day and per closed trade, and the Brain note."""

import csv
import io
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from config import firm
from memory.brain_firm import clip, idea_file, money, note, section
from storage import logs
from storage.files import json_lines, rows
from storage.lessons import hidden_lesson, lesson_status

DAY_FIELDS = ("date", "value", "spendable", "costs_paid", "closed_result", "closed_trades", "positions", "paused")
TRADE_FIELDS = ("id", "ticker", "opened", "closed", "what", "result", "why")
SCREEN_FIELDS = ("date", "decided", "next")
TREND_FIELDS = ("date", "share", "value", "held_value", "ended")
SWITCHES = {"state/desk/HALT": "new option spreads", "state/HALT": "the ANT weekly test", "state/SPY/HALT": "the SPY weekly test"}
SLEEVES = {"ANT": "state/state.json", "SPY": "state/SPY/state.json"}
NO_TRADE_BECAUSE = {"no IV or RV": "No price data", "daily risk check": "A daily risk check failed", "< 3%": "Options not rich enough",
                    "trend": "No clear trend", "kill switch": "Trading was paused", "daily loss limit": "Daily loss limit hit"}


def write_csv(path: Path, fields: tuple[str, ...], entries: Iterable[Mapping[str, Any]]) -> None:
    out = io.StringIO()
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(entries)
    path.write_text(out.getvalue())


def trend_line(row: Mapping[str, str]) -> str:
    """One day of the paper trend rule in plain words."""
    share = float(row["share"])
    holding = f"holding {share:.0%} TQQQ" if share else "in cash"
    result = f"${float(row['value']):,.0f} against ${float(row['held_value']):,.0f} for holding QQQ; {holding}"
    return f"ended: {result}" if row["ended"] == "yes" else result


def decided(actions: list[str]) -> str:
    """The day's screen result in plain words."""
    out = []
    for action in actions:
        if not action.startswith("no trade: "):
            out.append(clip(action, 40) + ".")
            continue
        reasons: dict[str, list[str]] = {}
        for ticker, why in re.findall(r"(?:^|; )(\S+) \((.*?)\)(?=; |$)", action.removeprefix("no trade: ")):
            reasons.setdefault(next((plain for mark, plain in NO_TRADE_BECAUSE.items() if mark in why), clip(why, 8)), []).append(ticker)
        out.append("No trade. " + " ".join(f"{why}: {', '.join(tickers)}." for why, tickers in reasons.items()))
    return " ".join(out)


def sleeve_trades(root: Path) -> dict[str, dict[str, str]]:
    from trading import vrp
    found = {}
    for ticker, file in SLEEVES.items():
        path = root / file
        try:
            closed = json.loads(path.read_text()).get("closed", [])
        except (OSError, ValueError):
            closed = []
        for t in closed:
            strikes = "/".join(f"{leg['strike']:g}" for leg in t.get("legs", []))
            opened = " ".join(text for rule, text in t.get("open_reasons", []) if rule == "R5")
            found[f"{ticker} weekly #{t['id']}"] = {
                "ticker": ticker, "opened": t.get("opened", "")[:10],
                "what": f"{t.get('structure', 'trade').replace('_', ' ')} {strikes}, {t.get('contracts', 1)} contracts, weekly test",
                "why": f"Opened: {opened or 'not recorded'} Closed: {(t.get('close_reason') or ['', 'not recorded'])[1]}"}
    orders = json_lines(root / "state" / "TEST" / "orders.jsonl")
    opening = {r["client_order_id"]: r for r in orders if not r.get("closes")}
    for r in orders:
        if r.get("closes") and r.get("pnl") is not None:
            first = opening.get(r["closes"], {})
            legs = [o for leg in r["legs"] if (o := vrp.parse_occ(leg["symbol"]))]
            strikes = "/".join(sorted(f"{o['strike']:g}" for o in legs))
            found[r["closes"]] = {"ticker": legs[0]["root"], "opened": first.get("time", "")[:10],
                                  "what": f"test {'put' if legs[0]['right'] == 'P' else 'call'} credit spread {strikes}, asked for by the client",
                                  "why": first.get("note", "not recorded")}
    return found


def desk_trades(root: Path) -> dict[str, dict[str, str]]:
    book = root / "state" / "desk" / "book.json"
    opened = {e["client_order_id"]: e["date"] for e in (json.loads(book.read_text()).values() if book.exists() else [])}
    found = {}
    for i, r in enumerate(json_lines(root / "state" / "desk" / "closed.jsonl")):
        key = r.get("id") or f"desk-{i}"
        kind = (r.get("scenario") or "option spread").split("|")[0].replace("_", " ").lower()
        found[key] = {"ticker": r.get("ticker", "desk"), "opened": opened.get(key, ""), "what": f"{kind}, {r.get('contracts', 1)} contracts",
                      "why": f"Exit rule: {r['rule'].replace('_', ' ').lower()}" if r.get("rule") else "not recorded"}
    return found


def closed_trades(root: Path) -> list[dict[str, str]]:
    """The saved trades plus any new closed one, named by ticker and close date so no broker id is kept."""
    from reporting import metrics
    saved = rows(root / "records" / "trades.csv")
    details = sleeve_trades(root) | desk_trades(root)
    unmatched = list(saved)
    for t in sorted(metrics.trades(), key=lambda t: (t["closed"], t["id"])):
        d = details.get(t["id"], {"ticker": "trade", "opened": "", "what": t["strategy"], "why": "not recorded"})
        new = {**d, "closed": t["closed"], "result": f"{t['pnl']:.2f}"}
        same = next((old for old in unmatched if all(old[k] == new[k] for k in ("ticker", "closed", "what", "result"))), None)
        if same:
            unmatched.remove(same)
            continue
        base = f"{new['ticker']}-{new['closed']}"
        taken = {x["id"] for x in saved}
        saved.append({"id": next(name for n in range(1, len(saved) + 2) if (name := base if n == 1 else f"{base}-{n}") not in taken), **new})
    return sorted(saved, key=lambda x: (x["closed"], x["id"]))


def screen_days(root: Path) -> list[Mapping[str, str]]:
    saved: dict[str, Mapping[str, str]] = {r["date"]: r for r in rows(root / "records" / "screen_days.csv")}
    for path in sorted((root / "state" / "desk").glob("day_*.json")):
        day, stamp = json.loads(path.read_text()), path.stem.removeprefix("day_")
        date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
        if day.get("actions"):
            saved[date] = {"date": date, "decided": decided(day["actions"]), "next": (day.get("next") or "").removeprefix("Next: ")}
    return [saved[date] for date in sorted(saved)]


def save_day(root: Path) -> str:
    """Write today's numbers, closed trades and screen decisions to records/, reading the broker only."""
    from reporting import results
    from trading import alpaca, vrp
    positions = alpaca.positions()
    value = vrp.payable_equity(float(alpaca.account()["equity"]), positions)
    bought, closed = results.expense_rows(), closed_trades(root)
    held = [f"{p['symbol']} x {p['qty']}" for p in positions if p["symbol"] != firm.COST_FUND]
    today = {"date": str(logs.now_et().date()), "value": round(value, 2), "spendable": round(firm.spendable(value, positions), 2),
             "costs_paid": bought[-1][5] if bought else 0, "closed_result": round(sum(float(t["result"]) for t in closed), 2), "closed_trades": len(closed),
             "positions": "; ".join(sorted(held)), "paused": "; ".join(what for file, what in SWITCHES.items() if (root / file).exists())}
    records = root / "records"
    days: list[Mapping[str, Any]] = [*(r for r in rows(records / "fund_days.csv") if r["date"] != today["date"]), today]
    write_csv(records / "fund_days.csv", DAY_FIELDS, sorted(days, key=lambda r: str(r["date"])))
    write_csv(records / "trades.csv", TRADE_FIELDS, closed)
    write_csv(records / "screen_days.csv", SCREEN_FIELDS, screen_days(root))
    return f"saved {today['date']}: fund value {money(value)}, {len(closed)} closed trades"


def trade_note(t: Mapping[str, str]) -> str:
    days = [f"- {label}: [[{t[key]}]]" for key, label in (("opened", "Opened"), ("closed", "Closed")) if t[key]]
    body = [f"- What: {t['what']}", f"- Result after fees: {money(t['result'])}", f"- Why: {t['why']}", *days]
    return note(t["id"], "trade", {}, body)


def day_entries(root: Path, strategies: Mapping[str, Mapping[str, str]]) -> dict[str, dict[str, list[str]]]:
    """For every day with something recorded, the lines of each section of its note."""
    records = root / "records"
    days: dict[str, dict[str, list[str]]] = {}

    def add(date: str, heading: str, line: str) -> None:
        if date:
            days.setdefault(date, {}).setdefault(heading, []).append(line)

    for r in rows(records / "screen_days.csv"):
        add(r["date"], "What we decided and why", f"- {r['decided']}")
        add(r["date"], "What's next", f"- {r['next']}")
    for t in rows(records / "trades.csv"):
        add(t["opened"], "Trades", f"- Opened [[{t['id']}]]: {t['what']}")
        add(t["closed"], "Trades", f"- Closed [[{t['id']}]]: {money(t['result'])}")
    for r in rows(records / "fund_days.csv"):
        add(r["date"], "Money", f"- Fund value {money(r['value'])}. See [[Fund]].")
    experiments, known = root / "records" / "experiments.json", root / "records" / "strategies.json"
    strategies = json.loads(known.read_text()) if known.exists() else {}
    for e in json.loads(experiments.read_text()) if experiments.exists() else []:
        tested = "".join(f" [[{strategies[key]['name']}]]" for key in e.get("strategies", []) if key in strategies)
        latest = {result["run"][:10]: result["verdict"] for result in e["results"]}
        if e["registered"] not in latest:
            add(e["registered"], "Tests", f"- Set up {e['id']}: {clip(e['metric'], 10)}{tested}")
        for date, verdict in latest.items():
            add(date, "Tests", f"- {e['id']}: {clip(verdict, 10)}{tested}")
    for r in rows(records / "trend_days.csv"):
        add(r["date"], "Tests", f"- Paper rule trend-paper-01: {trend_line(r)}")
    for x in json_lines(records / "lessons.jsonl"):
        seats = ", ".join(f"[[{seat}]]" for seat in x["seats"] if seat in firm.SEATS)
        text = "(later retired)" if x.get("retired") else "(on trial)" if lesson_status(x) == "trial" else clip(x["lesson"], 30)
        add(x["date"], "What we learned", f"- [[{x['id']}]]{f' for {seats}' if seats else ''}: {text}")
    for x in json_lines(records / "ideas.jsonl"):
        add(x["date"], "Ideas", f"- [[{Path(idea_file(x['id'], strategies)).stem}]] ({x['status']}): {clip(x['claim'], 16)}")
    for r in json_lines(records / "ledger.jsonl"):
        who = f"[[{r['seat']}]]" if r["seat"] in firm.SEATS else r["seat"]
        add(r["date"], "Work done", f"- {who}: {clip(r['task'], 14)} -> {clip(r['outcome'], 10)}")
        add(r["date"], "What's next", f"- {who}: {clip(r['next_time'], 18)}")
    return days


def day_notes(root: Path, strategies: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    days = day_entries(root, strategies)
    order = sorted(days)
    files = {}
    for i, date in enumerate(order):
        near = [f"{label}: [[{order[j]}]]" for label, j in (("Before", i - 1), ("After", i + 1)) if 0 <= j < len(order)]
        headings = ("What we decided and why", "Trades", "Money", "Tests", "Ideas", "What we learned", "Work done", "What's next")
        body = [". ".join(near), "", *[line for h in headings for line in section(h, days[date].get(h, []))]]
        files[f"Days/{date}.md"] = note(date, "day", {}, body)
    return files


def loop_note(root: Path, strategies: Mapping[str, Mapping[str, str]], learnings: Mapping[str, str]) -> str:
    """The loop from idea to trade, each step with a recent real example."""
    records = root / "records"
    ideas = json_lines(records / "ideas.jsonl")
    idea = next((x for x in reversed(ideas) if x["id"] in learnings), ideas[-1] if ideas else None)
    key = idea["id"] if idea and idea["id"] in learnings else next(iter(learnings), None)
    lesson = next((x for x in reversed(json_lines(records / "lessons.jsonl")) if not hidden_lesson(x)), None)
    seat = next((s for s in (lesson or {}).get("seats", []) if s in firm.SEATS), firm.PORTFOLIO_MANAGER)
    trades = rows(records / "trades.csv")

    def example(link: str | None) -> str:
        return f"[[{link}]]" if link else "none yet"

    steps = [f"1. **Idea**: we write down an idea and where it came from. {example(Path(idea_file(idea['id'], strategies)).stem if idea else None)}",
             f"2. **Test**: we replay its rule on past prices. {example(strategies[key]['name'] if key else None)}",
             f"3. **Learning**: the result in one kind of market. {example(learnings[key] if key else None)}",
             f"4. **Lesson**: what we will do differently. {example(lesson['id'] if lesson else None)}",
             f"5. **Agent**: the seat that must use that lesson. {example(seat)}",
             f"6. **Trade**: paper money at work, only if the limits allow. {example(trades[-1]['id'] if trades else None)}",
             "7. Back to **Idea**: the result raises the next question."]
    return note("Brain", "brain", {}, [*steps, "", "The money today: [[Fund]]. The team: [[Firm.canvas]]. Our judgment: [[Brain score]]"])


def history_notes(root: Path, strategies: Mapping[str, Mapping[str, str]], learnings: Mapping[str, str]) -> dict[str, str]:
    files = day_notes(root, strategies)
    files |= {f"Trades/{t['id']}.md": trade_note(t) for t in rows(root / "records" / "trades.csv")}
    files["Brain.md"] = loop_note(root, strategies, learnings)
    return files
