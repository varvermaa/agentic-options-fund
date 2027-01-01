#!/usr/bin/env python3
"""The Obsidian vault in brain/, built from records.

python3 fund.py brain                  rebuild the vault (offline)
python3 fund.py brain check                  print every lesson that breaks the proof, challenge or retest rules
python3 fund.py brain save-day         save today's fund numbers to records/fund_days.csv (reads the paper broker)
python3 fund.py brain recall [--seat <seat>] <words>   the best matching notes and the notes they link to, for one agent's brain
"""

import bisect
import datetime as dt
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config.firm import PORTFOLIO_MANAGER, SEATS
from memory.brain_days import history_notes, save_day
from memory.brain_firm import firm_notes, idea_notes, lesson_file, lesson_home, note, recall, section
from memory.brain_score import score_note
from storage import logs
from storage.files import json_lines, rows
from storage.lessons import NEW_LESSONS_AFTER, hidden_lesson, lesson_status

PAGE = Path(__file__).resolve().parent / "graph_page.html"
CLIENTS_OWN = "My notes"
MIN_TRADES_FOR_LEARNING = 10
MIN_TRADES_FOR_VERDICT = 30
T_LIMIT = 2.0
PANIC_VIX, CALM_VIX = 30.0, 16.0
RICH_GAP, CHEAP_GAP = 0.03, -0.03
NOT_TESTED = "Not tested yet: no trades recorded."
CALLOUT = {"loses": "danger", "unclear": "question", "promising": "success", "too early": "info"}


@dataclass(frozen=True)
class Band:
    """One level note: a band of one number at entry, with its exact definition."""

    name: str
    maths: str
    holds: Callable[["Trade"], bool]


@dataclass(frozen=True)
class Trade:
    """One backtest trade with the market numbers of its day."""

    strategy: str
    day: str
    ticker: str
    result: float
    harsh: float | None
    dte: float | None
    delta: float | None
    iv_rank: float | None
    theta: float | None
    vega: float | None
    market: str
    curve: str | None


@dataclass(frozen=True)
class Stats:
    """The numbers and verdict of a set of trades."""

    n: int
    won: float
    avg: float
    harsh: float | None
    t: float
    known: int

    def harsh_text(self) -> str:
        if self.harsh is None:
            return "unknown"
        return percent(self.harsh) + (f" ({self.known} of {plural(self.n)})" if self.known < self.n else "")

    @property
    def verdict(self) -> str:
        if self.n < MIN_TRADES_FOR_VERDICT:
            return "too early"
        if self.harsh is not None and self.avg > 0 and self.harsh > 0 and self.t >= T_LIMIT:
            return "promising"
        if self.harsh is not None and self.harsh < 0 and self.t <= -T_LIMIT:
            return "loses"
        return "unclear"

    def line(self) -> str:
        if not self.n:
            return NOT_TESTED
        return f"{plural(self.n)}. {self.won:.0%} won. Average {percent(self.avg)} at normal costs, {self.harsh_text()} at harsh costs. Month-clustered t {self.t:.1f}."


def has(value: float | None, test: Callable[[float], bool]) -> bool:
    return value is not None and test(value)


DTE = "Days from entry to expiry"
DELTA = "Size of the delta of the main option at entry (the sold leg of a credit spread, the bought leg otherwise)"
RANK = "Implied volatility rank: (30-day IV today - lowest of the past year) / (highest - lowest) x 100"
BANDS = (
    Band("Expiry 0-7 days", f"{DTE}: 0 to 7.", lambda t: has(t.dte, lambda v: v <= 7)),
    Band("Expiry 8-21 days", f"{DTE}: 8 to 21.", lambda t: has(t.dte, lambda v: 7 < v <= 21)),
    Band("Expiry 22-35 days", f"{DTE}: 22 to 35.", lambda t: has(t.dte, lambda v: 21 < v <= 35)),
    Band("Expiry 36-60 days", f"{DTE}: 36 to 60.", lambda t: has(t.dte, lambda v: 35 < v <= 60)),
    Band("Expiry over 60 days", f"{DTE}: more than 60.", lambda t: has(t.dte, lambda v: v > 60)),
    Band("Delta under 0.15", f"{DELTA}: below 0.15.", lambda t: has(t.delta, lambda v: abs(v) < 0.15)),
    Band("Delta 0.15-0.30", f"{DELTA}: 0.15 up to, not including, 0.30.", lambda t: has(t.delta, lambda v: 0.15 <= abs(v) < 0.30)),
    Band("Delta 0.30-0.45", f"{DELTA}: 0.30 up to, not including, 0.45.", lambda t: has(t.delta, lambda v: 0.30 <= abs(v) < 0.45)),
    Band("Delta 0.45 and over", f"{DELTA}: 0.45 or more.", lambda t: has(t.delta, lambda v: abs(v) >= 0.45)),
    Band("Low volatility rank", f"{RANK}: below 30.", lambda t: has(t.iv_rank, lambda v: v < 30)),
    Band("Middle volatility rank", f"{RANK}: 30 to 70.", lambda t: has(t.iv_rank, lambda v: 30 <= v <= 70)),
    Band("High volatility rank", f"{RANK}: above 70.", lambda t: has(t.iv_rank, lambda v: v > 70)),
    Band("Normal volatility curve", "VIX is below VIX3M on the entry day.", lambda t: t.curve == "normal"),
    Band("Inverted volatility curve", "VIX is at or above VIX3M on the entry day.", lambda t: t.curve == "inverted"),
)
REGIMES = {
    "Panic": f"VIX is {PANIC_VIX:.0f} or more.",
    "Fall": f"VIX is under {PANIC_VIX:.0f} and the S&P 500 is not above its 200-day average.",
    "Calm rise": f"the S&P 500 is above its 200-day average and VIX is under {CALM_VIX:.0f}.",
    "Nervous rise": f"the S&P 500 is above its 200-day average and VIX is {CALM_VIX:.0f} or more, under {PANIC_VIX:.0f}.",
}
PRICES = {
    "rich options": f"implied minus realised volatility is {RICH_GAP * 100:.0f} points or more.",
    "cheap options": f"implied minus realised volatility is {CHEAP_GAP * 100:.0f} points or less.",
    "fair options": f"implied minus realised volatility is between {CHEAP_GAP * 100:.0f} and {RICH_GAP * 100:.0f} points.",
    "option price unknown": "implied minus realised volatility was not recorded.",
}


def percent(value: float) -> str:
    return f"{value:+.1%}"


def plural(n: int) -> str:
    return f"{n} trade{'' if n == 1 else 's'}"


def mean(values: list[float]) -> float:
    return math.fsum(values) / len(values)


def clustered_t(trades: list[Trade]) -> float:
    months: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        months[t.day[:7]].append(t.result)
    if len(months) < 3:
        return 0.0
    average = mean([t.result for t in trades])
    spread = math.fsum(math.fsum(r - average for r in q) ** 2 for q in months.values())
    error = math.sqrt(len(months) / (len(months) - 1) * spread) / len(trades)
    return average / error if error > 1e-12 else 0.0


def stats(trades: list[Trade]) -> Stats:
    if not trades:
        return Stats(0, 0.0, 0.0, None, 0.0, 0)
    harsh = [t.harsh for t in trades if t.harsh is not None]
    return Stats(len(trades), sum(t.result > 0 for t in trades) / len(trades), mean([t.result for t in trades]), mean(harsh) if harsh else None, clustered_t(trades), len(harsh))


def number(text: str | None) -> float | None:
    return float(text) if text else None


def regime(day: dict[str, str]) -> str:
    if float(day["vix"]) >= PANIC_VIX:
        return "Panic"
    if float(day["sp500"]) <= float(day["average_200"]):
        return "Fall"
    return "Calm rise" if float(day["vix"]) < CALM_VIX else "Nervous rise"


def price_level(gap: float | None) -> str:
    if gap is None:
        return "option price unknown"
    return "rich options" if gap >= RICH_GAP else "cheap options" if gap <= CHEAP_GAP else "fair options"


def load_trades(records: Path, days: list[dict[str, str]]) -> list[Trade]:
    dates = [d["date"] for d in days]
    trades = []
    for row in rows(records / "backtests.csv"):
        at = bisect.bisect_right(dates, row["day"]) - 1
        if at < 0:
            raise ValueError(f"no market numbers on or before {row['day']}")
        day = days[at]
        vix3m = number(day["vix3m"])
        curve = None if vix3m is None else "normal" if float(day["vix"]) < vix3m else "inverted"
        trades.append(Trade(row["strategy"], row["day"], row["ticker"], float(row["result"]), number(row["harsh"]), number(row["dte"]), number(row["delta"]),
                            number(row["iv_rank"]), number(row["theta"]), number(row["vega"]), f"{regime(day)}, {price_level(number(row['gap']))}", curve))
    return trades


def grouped(trades: Iterable[Trade], key: Callable[[Trade], str]) -> dict[str, list[Trade]]:
    groups: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        groups[key(t)].append(t)
    return dict(sorted(groups.items()))


@dataclass
class Vault:
    """The records, grouped once, ready to be written as notes."""

    strategies: dict[str, dict[str, str]]
    kinds: dict[str, str]
    trades: list[Trade]
    days: list[dict[str, str]]
    all_lessons: list[dict[str, Any]]
    proofs: dict[str, list[str]]

    def __post_init__(self) -> None:
        self.lessons = [x for x in self.all_lessons if x.get("strategies") and not hidden_lesson(x)]
        self.by_strategy = grouped(self.trades, lambda t: t.strategy)
        self.order = sorted(self.strategies, key=lambda k: (self.strategies[k]["bet"], self.name(k)))
        self.learnings = {(s, m): q for s in self.order for m, q in grouped(self.by_strategy.get(s, []), lambda t: t.market).items() if len(q) >= MIN_TRADES_FOR_LEARNING}
        self.bets = sorted({s["bet"] for s in self.strategies.values()})

    def name(self, strategy: str) -> str:
        return self.strategies[strategy]["name"]

    def title(self, strategy: str, market: str) -> str:
        return f"{self.name(strategy)} - {market}"


def load(root: Path) -> Vault:
    records = root / "records"
    known = records / "strategies.json"
    strategies = json.loads(known.read_text()) if known.exists() else {}
    days = sorted(rows(records / "market_days.csv"), key=lambda d: d["date"])
    kinds = defaultdict(lambda: "Unknown kind", {r["ticker"]: r["kind"] for r in rows(records / "stocks.csv")})
    return Vault(strategies, kinds, load_trades(records, days), days, json_lines(records / "lessons.jsonl"), proof_links(root, strategies))


def proof_links(root: Path, strategies: dict[str, dict[str, str]]) -> dict[str, list[str]]:
    """Every experiment and closed trade a lesson may rest on, with the notes that show it."""
    path = root / "records" / "experiments.json"
    experiments = json.loads(path.read_text()) if path.exists() else []
    found = {e["id"]: [strategies[k]["name"] for k in e.get("strategies", []) if k in strategies] for e in experiments}
    return found | {t["id"]: [t["id"]] for t in rows(root / "records" / "trades.csv")}


def broken_rules(lesson: dict[str, Any], known: Iterable[str]) -> list[str]:
    status, proof = lesson_status(lesson), lesson.get("proof") or []
    proposer, challenger, retest = (lesson.get(k) for k in ("proposed_by", "challenged_by", "retest"))
    trusted = status == "trusted"
    checks = {
        "status must be trial or trusted": status not in ("trial", "trusted"),
        "no proof: name a recorded experiment or closed trade": not proof,
        f"proof not on record: {', '.join(p for p in proof if p not in known)}": any(p not in known for p in proof),
        "proposed_by must name an agent": proposer not in SEATS,
        "trusted needs a challenge from an agent other than the proposer": trusted and (challenger not in SEATS or challenger == proposer),
        "trusted with no automated check needs a retest date": trusted and not lesson.get("enforced_by") and not retest,
        "retest must be a date like 2027-01-31": bool(retest) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(retest)),
    }
    return [text for text, broken in checks.items() if broken]


def lesson_problems(root: Path = ROOT) -> list[str]:
    """One line for each rule a new lesson that is not retired breaks."""
    known = proof_links(root, {})
    new = [x for x in json_lines(root / "records" / "lessons.jsonl") if x["date"] > NEW_LESSONS_AFTER and not x.get("retired")]
    return [f"lesson {x['id']}: {text}" for x in new for text in broken_rules(x, known)]


def yesterday() -> str:
    return (dt.date.today() - dt.timedelta(days=1)).isoformat()


def due_lessons(lessons: list[dict[str, Any]], due_by: str) -> list[dict[str, Any]]:
    """The trusted lessons whose retest date is no later than due_by."""
    return [x for x in lessons if not hidden_lesson(x) and x.get("retest") and x["retest"] <= due_by]


def callout(s: Stats) -> list[str]:
    luck = ["> Too few or too uneven to rule out luck."] if s.n and s.verdict in ("too early", "unclear") else []
    return [f"> [!{CALLOUT[s.verdict]}] Verdict: {s.verdict}", f"> {s.line()}", *luck, ""]


def table(first: str, entries: list[tuple[str, Stats]]) -> list[str]:
    head = [f"| {first} | Trades | Won | Normal | Harsh | t | Verdict |", "|---|---|---|---|---|---|---|"]
    body = [f"| [[{name}]] | {s.n} | {s.won:.0%} | {percent(s.avg)} | {s.harsh_text()} | {s.t:.1f} | {s.verdict} |" for name, s in entries]
    return [*head, *body, ""]


def greek(values: list[float | None], unit: str) -> str:
    known = [v for v in values if v is not None]
    return f"{mean(known):+.2f} dollars {unit}" if known else "not recorded"


def strategy_note(v: Vault, key: str) -> str:
    info, trades = v.strategies[key], v.by_strategy.get(key, [])
    total = stats(trades)
    markets = [f"- [[{v.title(key, m)}]]: {stats(q).verdict}, {plural(len(q))}, average {percent(stats(q).avg)}" if len(q) >= MIN_TRADES_FOR_LEARNING
               else f"- {m}: {plural(len(q))}, too few to judge" for m, q in grouped(trades, lambda t: t.market).items()]
    levels = [f"- [[{b.name}]]: {plural(n)}" for b in BANDS if (n := sum(b.holds(t) for t in trades))]
    greeks = [f"- Theta at entry: {greek([t.theta for t in trades], 'a day')}", f"- Vega at entry: {greek([t.vega for t in trades], 'per volatility point')}"] if trades else []
    lessons = [f"- [[{x['id']}]]" for x in v.lessons if key in x["strategies"]]
    body = [f"Bet: [[{info['bet']}]]", "", info["how"], "", f"Status: **{info['status']}**. {info['verdict']}.", f"Source: {info['source']}", "",
            *(callout(total) if trades else [NOT_TESTED, ""]), *section("Market types", markets), *section("Levels", levels),
            *section("Average greeks of one spread", greeks), *section("Lessons", lessons)]
    return note(info["name"], "strategy", {"bet": info["bet"], "status": info["status"], "trades": total.n}, body)


def top_stocks(trades: list[Trade]) -> list[str]:
    """The three stocks with the most trades, ties by name."""
    counts = grouped(trades, lambda t: t.ticker)
    return sorted(counts, key=lambda ticker: (-len(counts[ticker]), ticker))[:3]


def learning_note(v: Vault, key: str, market: str, trades: list[Trade]) -> str:
    total = stats(trades)
    top = top_stocks(trades)
    kinds = []
    for kind, q in grouped(trades, lambda t: v.kinds[t.ticker]).items():
        s = stats(q)
        stocks = ", ".join(f"{f'[[{ticker}]]' if ticker in top else ticker} ({len(x)})" for ticker, x in grouped(q, lambda t: t.ticker).items())
        kinds.append(f"- [[{kind}]]: {plural(s.n)}, {s.won:.0%} won, {percent(s.avg)} normal, {s.harsh_text()} harsh. Stocks: {stocks}")
    body = [*callout(total), f"Strategy [[{v.name(key)}]] in market [[{market}]].", "", *section("By stock kind", kinds)]
    return note(v.title(key, market), "learning", {"strategy": v.name(key), "market": market, "trades": total.n, "verdict": total.verdict}, body)


def market_note(v: Vault, market: str, trades: list[Trade]) -> str:
    kind, price = market.split(", ", 1)
    maths = ["> [!abstract] Definition", f"> {kind}: {REGIMES[kind]}", f"> {price.capitalize()}: {PRICES[price]}", ""]
    judged = [(v.title(s, m), stats(q)) for (s, m), q in v.learnings.items() if m == market]
    few = [f"- [[{v.name(s)}]]: {plural(n)}, too few to judge" for s in v.order if 0 < (n := sum(t.strategy == s for t in trades)) < MIN_TRADES_FOR_LEARNING]
    body = [*maths, f"All strategies pooled: {stats(trades).line()}", "", *section("Learnings", table("Learning", judged) if judged else []), *section("Too few trades", few)]
    return note(market, "market", {"trades": len(trades)}, body)


def level_note(v: Vault, band: Band, trades: list[Trade]) -> str:
    entries = [(v.name(s), stats(q)) for s in v.order if (q := [t for t in trades if t.strategy == s])]
    pooled = f"All strategies pooled: {stats(trades).line()}"
    body = ["> [!abstract] Definition", f"> {band.maths}", "", pooled, "", *section("Strategies in this band", table("Strategy", entries))]
    return note(band.name, "level", {"trades": len(trades)}, body)


def kind_note(v: Vault, kind: str, trades: list[Trade]) -> str:
    stocks = [(ticker, stats(q)) for ticker, q in grouped(trades, lambda t: t.ticker).items()]
    return note(kind, "kind", {"trades": len(trades)}, [f"All strategies pooled: {stats(trades).line()}", "", *section("Stocks", table("Stock", stocks))])


def stock_note(v: Vault, ticker: str, trades: list[Trade]) -> str:
    lines = []
    for key, q in sorted(grouped(trades, lambda t: t.strategy).items(), key=lambda item: v.order.index(item[0])):
        judged = [(m, len(x)) for m, x in grouped(q, lambda t: t.market).items() if (key, m) in v.learnings]
        links = [f"[[{v.title(key, m)}]] ({n})" for m, n in judged if ticker in top_stocks(v.learnings[key, m])]
        others = len(judged) - len(links)
        rest = [f"{others} {'other ' if links else ''}learning{'' if others == 1 else 's'} not linked"] if others else []
        s = stats(q)
        lines.append(f"- [[{v.name(key)}]]: {plural(s.n)}, average {percent(s.avg)}. {', '.join([*links, *rest])}".rstrip())
    body = [f"Kind: [[{v.kinds[ticker]}]]", "", f"All strategies pooled: {stats(trades).line()}", "", *section("Strategies", lines)]
    return note(ticker, "stock", {"kind": v.kinds[ticker], "trades": len(trades)}, body)


def bet_note(v: Vault, bet: str) -> str:
    keys = [k for k in v.order if v.strategies[k]["bet"] == bet]
    lines = [f"- [[{v.name(k)}]]: {v.strategies[k]['status']}, {plural(s.n)}" + (f", average {percent(s.avg)}, {s.verdict}" if s.n else "")
             for k in keys for s in [stats(v.by_strategy.get(k, []))]]
    pooled = stats([t for t in v.trades if t.strategy in keys])
    return note(bet, "bet", {"trades": pooled.n}, [f"All strategies pooled: {pooled.line()}", "", *section("Strategies", lines)])


def proof_line(v: Vault, lesson: dict[str, Any]) -> str:
    shown = []
    for key in lesson.get("proof") or []:
        links = ", ".join(f"[[{name}]]" for name in v.proofs.get(key, []))
        shown.append(links if v.proofs.get(key) == [key] else f"{key} ({links})" if links else key)
    if shown:
        return f"Proof: {', '.join(shown)}"
    return "Proof: none" if lesson["date"] > NEW_LESSONS_AFTER else "Proof: described above, not linked to a record"


def standing(v: Vault, lesson: dict[str, Any]) -> list[str]:
    retest = lesson.get("retest") or ("none, code enforces it" if lesson.get("enforced_by") else "not set")
    return [f"- Status: {lesson_status(lesson)}", f"- {proof_line(v, lesson)}", f"- Proposed by: {lesson.get('proposed_by') or 'not recorded'}",
            f"- Challenged by: {lesson.get('challenged_by') or 'not recorded'}", f"- Retest: {retest}", ""]


def lesson_note(v: Vault, lesson: dict[str, Any]) -> str:
    links = [f"- [[{v.name(k)}]]" for k in lesson.get("strategies", []) if k in v.strategies]
    retired = ["> [!warning] Retired: do not follow", f"> {lesson['retired']}", ""] if lesson.get("retired") else []
    home = lesson_home(lesson)
    linked_seats = [PORTFOLIO_MANAGER] if home is None else [s for s in (home, PORTFOLIO_MANAGER) if s in lesson["seats"]]
    named = [s for s in lesson["seats"] if s in SEATS and s not in linked_seats]
    seats = ", ".join([*(f"[[{seat}]]" for seat in linked_seats), *named])
    linked = [f"Day: [[{lesson['date']}]]", "", f"Agents: {seats}", ""]
    body = [*retired, lesson["lesson"], "", f"Evidence: {lesson['evidence']}", "", *standing(v, lesson), *linked, *section("Came from", links)]
    return note(lesson["id"], "lesson", {"date": lesson["date"]}, body)


def today(v: Vault, markets: Iterable[str]) -> list[str]:
    if not v.days:
        return ["No market numbers recorded."]
    day = v.days[-1]
    kind = regime(day)
    side = "above" if float(day["sp500"]) > float(day["average_200"]) else "not above"
    links = ", ".join(f"[[{m}]]" for m in markets if m.startswith(f"{kind},"))
    text = f"**{kind}** on {day['date']}: VIX {float(day['vix']):.1f}, S&P 500 {float(day['sp500']):.0f}, {side} its 200-day average {float(day['average_200']):.0f}."
    return ["> [!important] Today's market type", f"> {text}", "> Whether options are rich or cheap depends on each stock.", "", *([f"Tested before in: {links}"] if links else [])]


def home_note(v: Vault, markets: list[str], levels: list[str], kinds: list[str], firm_files: Iterable[str], due: list[dict[str, Any]]) -> str:
    verdicts = {key: stats(q).verdict for key, q in v.learnings.items()}
    found = {word: [f"- [[{v.title(*key)}]]: {plural(len(v.learnings[key]))}, average {percent(stats(v.learnings[key]).avg)}" for key, x in verdicts.items() if x == word]
             for word in ("promising", "loses")}
    said = {"loses": "lose", "promising": "look promising"}
    counts = ", ".join(f"{sum(x == word for x in verdicts.values())} {said.get(word, word)}" for word in CALLOUT)
    luck = ["> [!warning] Luck", f"> {len(verdicts)} learnings were judged at once ({counts}). With this many, some look good or bad by chance.", ""]
    latest = [f"Latest day: [[{max(Path(f).stem for f in firm_files if f.startswith('Days/'))}]]", ""] if any(f.startswith("Days/") for f in firm_files) else []
    main = {"Agents": [f for f in firm_files if f.startswith("Agents/") and Path(f).stem == Path(f).parent.name], "Ideas": [f for f in firm_files if f.startswith("Ideas/")],
            "Sources": [f for f in firm_files if f.startswith("Sources/")]}
    start = {folder: ", ".join(f"[[{Path(f).stem}]]" for f in found_files) for folder, found_files in main.items()}
    top = ["How this brain works: [[Brain]]", "", "The fund: [[Fund]]", "", "How good our judgment is: [[Brain score]]", ""]
    front = [*top, *latest, *[line for folder, links in start.items() if links for line in (f"{folder}: {links}", "")]]
    retests = section("Due for retest", [f"- [[{x['id']}]]: retest date {x['retest']}" for x in due])
    body = [*front, *retests, *today(v, markets), "", "Open [[graph.html]] in a browser, or [[Learnings.canvas]] and [[Firm.canvas]] in Obsidian.", "", *luck,
            *section("Promising", found["promising"]), *section("Loses", found["loses"]),
            *section("Bets", [f"- [[{b}]]" for b in v.bets]), *section("Market types", [f"- [[{m}]]" for m in markets]),
            *section("Levels", [f"- [[{b}]]" for b in levels]), *section("Stock kinds", [f"- [[{k}]]" for k in kinds]),
            *section("Lessons", [f"- [[{x['id']}]]" for x in v.lessons])]
    return note("Home", "home", {"trades": len(v.trades)}, body)


def node_id(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def canvas(v: Vault) -> str:
    colors = {"loses": "1", "unclear": "3", "promising": "4", "too early": "5"}
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def add(path: str, x: int, y: int, color: str | None) -> str:
        nodes.append({"id": node_id(path), "type": "file", "file": path, "x": x, "y": y, "width": 360, "height": 100, **({"color": color} if color else {})})
        return node_id(path)

    def link(a: str, b: str) -> None:
        edges.append({"id": node_id(a + b), "fromNode": a, "fromSide": "right", "toNode": b, "toSide": "left"})

    y = 0
    for bet in v.bets:
        keys = [k for k in v.order if v.strategies[k]["bet"] == bet]
        heights = [max(1, sum(s == k for s, _ in v.learnings)) * 120 for k in keys]
        bet_id = add(f"Bets/{bet}.md", 0, y + (sum(heights) - 120) // 2, None)
        for key, height in zip(keys, heights, strict=True):
            total = stats(v.by_strategy.get(key, []))
            strategy_id = add(f"Strategies/{v.name(key)}.md", 520, y + (height - 120) // 2, colors[total.verdict] if total.n else None)
            link(bet_id, strategy_id)
            for i, (s, m) in enumerate(x for x in v.learnings if x[0] == key):
                link(strategy_id, add(f"Learnings/{v.title(s, m)}.md", 1040, y + 120 * i, colors[stats(v.learnings[s, m]).verdict]))
            y += height
    return json.dumps({"nodes": nodes, "edges": edges}, indent=1) + "\n"


def page(v: Vault, markets: list[str]) -> str:
    keys, tickers = v.order, sorted({t.ticker for t in v.trades})
    months = sorted({t.day[:7] for t in v.trades})
    strategy_at, ticker_at = {k: i for i, k in enumerate(keys)}, {k: i for i, k in enumerate(tickers)}
    market_at, month_at = {k: i for i, k in enumerate(markets)}, {k: i for i, k in enumerate(months)}
    flat: list[float | None] = []
    for t in v.trades:
        mask = sum(1 << i for i, b in enumerate(BANDS) if b.holds(t))
        flat += [strategy_at[t.strategy], market_at[t.market], ticker_at[t.ticker], month_at[t.day[:7]], t.result, t.harsh, mask]
    data = {
        "bets": v.bets,
        "strategies": [{k: v.strategies[s][k].replace("http", "") for k in ("name", "bet", "how", "status", "verdict")} for s in keys],
        "markets": [{"name": m, "maths": f"{m.split(', ')[0]}: {REGIMES[m.split(', ')[0]]} {m.split(', ')[1].capitalize()}: {PRICES[m.split(', ')[1]]}"} for m in markets],
        "stocks": [{"name": x, "kind": v.kinds[x]} for x in tickers],
        "levels": [{"name": b.name, "maths": b.maths} for b in BANDS],
        "trades": flat,
        "rules": {"minimum": MIN_TRADES_FOR_VERDICT, "t": T_LIMIT},
        "today": today(v, [])[1].lstrip("> ").replace("**", "") if v.days else "",
    }
    text = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("[[", "[ [")
    return PAGE.read_text().replace("__DATA__", text)


def build(root: Path = ROOT) -> dict[str, str]:
    v = load(root)
    by_market, by_ticker = grouped(v.trades, lambda t: t.market), grouped(v.trades, lambda t: t.ticker)
    by_kind = grouped(v.trades, lambda t: v.kinds[t.ticker])
    by_level = {b: q for b in BANDS if (q := [t for t in v.trades if b.holds(t)])}
    files = {f"Strategies/{v.name(k)}.md": strategy_note(v, k) for k in v.order}
    files |= {f"Learnings/{v.title(s, m)}.md": learning_note(v, s, m, q) for (s, m), q in v.learnings.items()}
    files |= {f"Markets/{m}.md": market_note(v, m, q) for m, q in by_market.items()}
    files |= {f"Levels/{b.name}.md": level_note(v, b, q) for b, q in by_level.items()}
    files |= {f"Kinds/{k}.md": kind_note(v, k, q) for k, q in by_kind.items()}
    files |= {f"Stocks/{x}.md": stock_note(v, x, q) for x, q in by_ticker.items()}
    files |= {f"Bets/{b}.md": bet_note(v, b) for b in v.bets}
    files |= {lesson_file(x): lesson_note(v, x) for x in v.all_lessons}
    files["Brain score.md"] = score_note(root)
    firm_files = firm_notes(root, v.all_lessons)
    most_tested = {s: v.title(s, m) for (s, m), q in sorted(v.learnings.items(), key=lambda item: len(item[1]))}
    firm_files |= history_notes(root, v.strategies, most_tested)
    firm_files |= idea_notes(root, v.strategies, [*files, *firm_files, "Home.md"])
    files |= firm_files
    due = due_lessons(v.all_lessons, yesterday())
    files["Home.md"] = home_note(v, list(by_market), [b.name for b in by_level], list(by_kind), firm_files, due)
    files["Learnings.canvas"] = canvas(v)
    files["graph.html"] = page(v, list(by_market))
    return files


def on_disk(vault: Path) -> list[Path]:
    """Every file of the vault except the client's own folder and Obsidian's dot folders."""
    found = [(p, p.relative_to(vault).parts) for p in sorted(vault.rglob("*")) if p.is_file()]
    return [p for p, parts in found if parts[0] != CLIENTS_OWN and not any(part.startswith(".") for part in parts)]


def write(root: Path = ROOT) -> int:
    files, vault = build(root), root / "brain"
    for path in on_disk(vault):
        if path.relative_to(vault).as_posix() not in files:
            path.unlink()
    for name, text in files.items():
        target = vault / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_bytes() != text.encode():
            target.write_bytes(text.encode())
    return len(files)


def rules_for_any_trade(lessons: list[dict[str, Any]], words: list[str], seat: str | None) -> str:
    """The manager's standing lessons no code enforces, shown when a word is a ticker the desk knows."""
    known = {r["ticker"] for r in rows(ROOT / "records" / "stocks.csv")} | {u["symbol"] for u in json.loads((ROOT / "config/desk.json").read_text())["universe"]}
    if not known & set(" ".join(words).split()):
        return ""
    lines = [f"{x['id']}: {x['lesson']}" for x in lessons if PORTFOLIO_MANAGER in x["seats"] and x.get("strategies") and not x.get("enforced_by")
             and not hidden_lesson(x) and (seat is None or lesson_home(x) in (None, seat))]
    return "\n".join(["Rules for any trade", *lines]) + "\n" if lines else ""


def answer(words: list[str], seat: str | None = None) -> str:
    lessons = load(ROOT).all_lessons
    due = {x["id"]: x["lesson"] for x in due_lessons(lessons, yesterday())}
    found = recall(build(), words, {x["id"] for x in lessons if hidden_lesson(x)}, due, seat, rules_for_any_trade(lessons, words, seat))
    logs.write("recall.jsonl", {"words": " ".join(words).upper().split()})
    return found


if __name__ == "__main__":
    match sys.argv[1:]:
        case []:
            print(f"brain: {write()} files")
        case ["check"]:
            failures = lesson_problems()
            print("\n".join(failures) or "lessons: all rules met")
            sys.exit(bool(failures))
        case ["save-day"]:
            print(save_day(ROOT))
        case ["recall", "--seat", seat, *_] if seat not in SEATS:
            sys.exit(f"unknown seat {seat}; seats: {', '.join(SEATS)}")
        case ["recall", "--seat", seat, *words] if words:
            print(answer(words, seat))
        case ["recall", *words] if words and words[0] != "--seat":
            print(answer(words))
        case _:
            sys.exit(__doc__)
