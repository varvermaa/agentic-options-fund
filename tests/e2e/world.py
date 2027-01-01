"""A throwaway copy of the fund wired to the fake exchange; tests act and observe only through the command line."""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
NOW = dt.datetime.now(ZoneInfo("America/New_York"))
TODAY = NOW.date()
CODE = ("agents", "cloud", "config", "contracts", "memory", "quality", "reporting", "storage", "trading", "fund.py", ".claude", "CLAUDE.md")
SAMPLE_RECORDS = ROOT / "tests/e2e/sample_records"
SHORT_STRIKE, LONG_STRIKE, DAYS_TO_EXPIRY = 87, 82, 38
NO_PREMIUM, WEEKLY_EXPIRY = 0.001, 7


class Result(NamedTuple):
    code: int
    text: str

    @property
    def reasons(self) -> list[str]:
        return next((line.split()[1:] for line in self.text.splitlines() if line.startswith("WAKE ")), [])


def day(offset: int) -> str:
    return (TODAY + dt.timedelta(days=offset)).isoformat()


def occ(ticker: str, days: int, right: str, strike: float) -> str:
    return f"{ticker}{TODAY + dt.timedelta(days=days):%y%m%d}{right}{int(strike * 1000):08d}"


def option(bid: float, ask: float, delta: float, iv: float) -> dict[str, Any]:
    return {"latestQuote": {"bp": round(bid, 2), "ap": round(ask, 2)}, "greeks": {"delta": delta}, "impliedVolatility": iv}


def put_chain(ticker: str, days: int, iv: float, price_step: float) -> dict[str, Any]:
    rows = {}
    for strike in range(80, 101):
        price, delta = 0.4 + price_step * (strike - 80), -(0.05 + 0.02 * (strike - 80))
        rows[occ(ticker, days, "P", strike)] = option(price - 0.02, price + 0.02, delta, iv)
    return rows


def closes(daily_step: float, wobble: float) -> list[float]:
    return [round(100 - daily_step * (60 - i) + wobble * (-1) ** i, 4) for i in range(60)]


class World:
    def __init__(self, folder: Path) -> None:
        self.folder = folder / "fund"
        self.book_path = folder / "exchange.json"
        self.folder.mkdir()
        for name in CODE:
            copy = shutil.copytree if (ROOT / name).is_dir() else shutil.copy
            copy(ROOT / name, self.folder / name)
        shutil.copytree(SAMPLE_RECORDS, self.folder / "records")
        reserve = {"asset_class": "us_equity", "symbol": "SGOV", "qty": "249", "avg_entry_price": "100.4", "market_value": "25000", "current_price": "100.4"}
        self.book: dict[str, Any] = {"account": {"equity": "100000", "last_equity": "100000", "cash": "75000", "buying_power": "75000"}, "positions": [reserve],
                                     "orders": [], "tickers": {}, "orders_fill": True, "calendar": [],
                                     "news": [{"created_at": "2026-12-22T14:00:00Z", "headline": "SPY rival slumps", "source": "wire"}]}
        self.set_minutes_to_close(20)
        self.set_events(macro_in_days=20)
        for ticker in ("ANT", "SPY", "SGOV"):
            self.list_ticker(ticker, iv=NO_PREMIUM)
        for sleeve in ("state", "state/SPY"):
            (self.folder / sleeve).mkdir(parents=True, exist_ok=True)
            (self.folder / sleeve / "HALT").write_text("weekly sleeves stay idle: these tests watch the desk")

    def save(self) -> None:
        self.book_path.write_text(json.dumps(self.book))

    def set_minutes_to_close(self, minutes: int) -> None:
        self.book["clock"] = {"is_open": True, "next_close": (NOW + dt.timedelta(minutes=minutes)).isoformat(), "next_open": day(1) + "T09:30:00-05:00"}

    def set_events(self, macro_in_days: int, company: list[dict[str, Any]] | None = None, earnings: dict[str, Any] | None = None) -> None:
        path = self.folder / "config/events.json"
        calendar = json.loads(path.read_text())
        macro = {"ticker": "MACRO", "date": day(macro_in_days), "kind": "CPI", "source": "test"}
        path.write_text(json.dumps({**calendar, "events": [macro, *(company or [])], "earnings": earnings or {}}))

    def confirmed_earnings(self, days: int) -> dict[str, Any]:
        return {"date": day(days), "confirmed": True, "checked": TODAY.isoformat(), "source": "test"}

    def list_ticker(self, ticker: str, iv: float = 0.30, daily_step: float = 0.1, wobble: float = 0.0, price_step: float = 0.2, days: int = DAYS_TO_EXPIRY) -> None:
        bars = [{"t": day(i - 60), "c": c} for i, c in enumerate(closes(daily_step, wobble))]
        self.book["tickers"][ticker] = {"options": put_chain(ticker, WEEKLY_EXPIRY, iv, price_step) | put_chain(ticker, days, iv, price_step), "bars": bars,
                                        "trade": {"p": 100.0, "t": NOW.isoformat()}}

    def change_option(self, strike: float, delta: float | None = -0.19, ticker: str = "SPY", **quote: Any) -> None:
        """Changes what the exchange now says about one option of the desk's expiry; a delta of None takes its Greeks away."""
        option = self.book["tickers"][ticker]["options"][occ(ticker, DAYS_TO_EXPIRY, "P", strike)]
        option["latestQuote"].update(quote)
        option["greeks"] = {} if delta is None else {"delta": delta}

    def quote(self, symbol: str, bid: float, ask: float) -> None:
        ticker = self.book["tickers"].setdefault(symbol[:-15], {"options": {}, "bars": [], "trade": {"p": 100.0}})
        old = ticker["options"].get(symbol, option(bid, ask, -0.2, 0.3))
        ticker["options"][symbol] = {**old, "latestQuote": {"bp": bid, "ap": ask}}

    def hold_leg(self, symbol: str, quantity: int, price: float) -> None:
        self.book["positions"].append({"asset_class": "us_option", "symbol": symbol, "qty": str(quantity), "avg_entry_price": str(price), "market_value": "0"})

    def hold_spread(self, ticker: str, close_cost: float, days: int = 20, credit: float = 1.0, contracts: int = 1) -> None:
        short, long = occ(ticker, days, "P", SHORT_STRIKE), occ(ticker, days, "P", LONG_STRIKE)
        self.hold_leg(short, -contracts, credit + 0.5)
        self.hold_leg(long, contracts, 0.5)
        self.quote(short, round(close_cost + 0.49, 2), round(close_cost + 0.51, 2))
        self.quote(long, 0.49, 0.51)

    def set_money(self, t_bills: float, cash: float) -> None:
        self.book["positions"][0]["market_value"] = str(t_bills)
        self.book["account"].update(cash=str(cash), buying_power=str(2 * cash))

    def cost_payments(self) -> list[dict[str, Any]]:
        return [o for o in self.book["orders"] if o.get("symbol") == "SGOV"]

    def halt(self) -> None:
        path = self.folder / "state/desk/HALT"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test")

    def closed_trades(self, *results: float) -> None:
        path = self.folder / "state/desk/closed.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"scenario": "BULL_PUT_SPREAD|up", "pnl": pnl}) + "\n" for pnl in results))

    def run(self, *command: str) -> Result:
        self.save()
        environment = {**os.environ, "PYTHONPATH": str(Path(__file__).parent / "fake_exchange"), "FAKE_EXCHANGE_BOOK": str(self.book_path)}
        done = subprocess.run([sys.executable, *command], cwd=self.folder, env=environment, capture_output=True, text=True, timeout=120)
        self.book = json.loads(self.book_path.read_text())
        assert "Traceback" not in done.stderr, done.stderr[-2000:]
        return Result(done.returncode, done.stdout + done.stderr)

    def ping(self) -> Result:
        return self.run("fund.py", "ping")

    def decide(self, ticker: str, read_news: bool = True, search_brain: bool = True, **changes: Any) -> Result:
        if search_brain:
            self.run("memory/brain.py", "recall", ticker)
        if read_news:
            self.run("reporting/market.py", "news", ticker)
        decision = {"ticker": ticker, "strategy": "BULL_PUT_SPREAD", "expiration": day(DAYS_TO_EXPIRY), "short_strike": SHORT_STRIKE, "long_strike": LONG_STRIKE,
                    "decision": "APPROVE", "confidence_score": 70, "binary_catalyst_detected": False, "sector": "test", "veto_reasons": [], "concise_rationale": "test",
                    "risk_review": {"by": "test-model", "verdict": "PASS", "reason": "nothing found", "manager_reply": None}}
        path = self.folder / "decision.json"
        path.write_text(json.dumps({k: v for k, v in {**decision, **changes}.items() if v is not ...}))
        return self.run("fund.py", "execute", str(path))

    def desk_orders(self, prefix: str = "DESK-") -> list[dict[str, Any]]:
        return [o for o in self.book["orders"] if o.get("client_order_id", "").startswith(prefix)]
