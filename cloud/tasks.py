#!/usr/bin/env python3
"""The task AWS runs: `python3 fund.py tasks schedule|test [watch|record|publish]` does that job, or all of them, and prints one JSON object."""
import contextlib
import datetime as dt
import gzip
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config.firm import COST_FUND
from contracts.contract import Spread
from memory import learnings
from trading import alpaca, desk, execute, test_trade, vrp, watch

TRADE_HOST = urllib.parse.urlsplit(alpaca.TRADE).netloc
ONE_ORDER = re.compile(r"/v2/orders/[A-Za-z0-9-]+")
CLOSING_SECONDS = 150
CHAIN_SECONDS = 35
ORDERS_SECONDS = 20
RUN_SECONDS = 200
KEEP_ONLY_WITHIN = 90
TABLE_SECONDS = 90
LAST_HOUR_MINUTES = 60
CHAIN_DAYS = (20, 60)
THREADS = 8
NOT_KEPT = {".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__", "state"}
type Alert = dict[str, str]


class RunDeadline(BaseException):
    """Not an Exception, so that no handler on the way swallows it."""


def out_of_time(*_: object) -> None:
    raise RunDeadline


def only_closes(body: object) -> bool:
    """True for a multi-leg order that can only close option positions."""
    if not isinstance(body, bytes | str):
        return False
    order = json.loads(body)
    legs = order.get("legs") or []
    return (order.get("order_class") == "mleg" and bool(legs) and all(str(l.get("position_intent")).endswith("_to_close") for l in legs)
            and all(str(part.get("symbol") or "").strip().upper() != COST_FUND for part in (order, *legs)))


def permitted(host: str, method: str, url: str, body: object) -> bool:
    if method == "GET":
        return True
    path = urllib.parse.urlsplit(url).path
    if host != TRADE_HOST:
        return False
    if method == "POST":
        return path == "/v2/orders" and only_closes(body)
    return method in ("PATCH", "DELETE") and bool(ONE_ORDER.fullmatch(path))


def allow_only_exits() -> None:
    """Every HTTP request of this process passes these two methods, so nothing but a read or an exit can leave it."""
    send, start = http.client.HTTPConnection.request, http.client.HTTPConnection.putrequest
    approved = threading.local()

    def checked(connection: http.client.HTTPConnection, method: str, url: str, body: Any = None, headers: Any = None, **kwargs: Any) -> None:
        if not permitted(getattr(connection, "_tunnel_host", None) or connection.host, method, url, body):
            raise PermissionError(f"the AWS task refuses to send {method} {url.split('?')[0]}")
        approved.line = (method, url)
        try:
            send(connection, method, url, body, headers or {}, **kwargs)
        finally:
            approved.line = None

    def only_checked(connection: http.client.HTTPConnection, method: str, url: str, *args: Any, **kwargs: Any) -> None:
        if method != "GET" and getattr(approved, "line", None) != (method, url):
            raise PermissionError(f"the AWS task refuses to send {method}")
        start(connection, method, url, *args, **kwargs)

    http.client.HTTPConnection.request = checked  # type: ignore[assignment,method-assign]
    http.client.HTTPConnection.putrequest = only_checked  # type: ignore[assignment,method-assign]


def alert(key: str, text: str) -> Alert:
    return {"key": key, "text": text}


def close_spread(s: Spread, cfg: dict[str, Any], today: dt.date) -> Alert | None:
    """One exit on fresh quotes; AWS has no state/, so two spreads on one ticker and expiry cannot be told apart: it alarms, the hourly desk closes."""
    short, long = s["short_symbol"], s["long_symbol"]
    quotes = desk.leg_quotes([short, long])
    due = vrp.exit_signal(s, quotes, today, cfg)
    if not due:
        if vrp.exit_mids(s, quotes) is not None:
            return None
        text = f"ALARM {s['ticker']} {short} / {long}: no two-sided quote, stop cannot be checked"
        return alert(text, text)
    rule = due[0]
    spread = f"{s['ticker']} {rule} {short} / {long}"
    contracts, why_not = execute.closable(short, long, s["contracts"])
    if not contracts:
        return alert(f"{why_not} {short} {long}", f"NO ORDER {spread}: {why_not}")
    cid = f"AWS-X-{s['ticker']}-{rule}-{round(s['entry_credit'] * 100)}-{dt.datetime.now(dt.UTC):%Y%m%d%H%M}"
    legs = [{"symbol": short, "side": "buy"}, {"symbol": long, "side": "sell"}]
    res = execute.execute(legs, contracts, quotes, cfg, True, cid)
    if res["status"] == "filled":
        return alert(f"closed {cid}", f"CLOSED {spread}: closed {contracts}x for {-res['net']:.2f} per share")
    return alert(f"unfilled {short} {long}", f"NOT CLOSED {spread}: the order did not fill ({res.get('order_status') or res.get('error')}); the next run tries again")


def close_due(due: list[watch.Due], cfg: dict[str, Any], today: dt.date, out: list[Alert]) -> None:
    """Closes each due spread, its price ladder shortened so that all of them fit in one run."""
    steps = len(due) * (len(cfg["chase_fracs"]) + cfg["exit_extra_ticks"])
    wait = max(1, min(cfg["chase_wait_sec"], CLOSING_SECONDS // steps))
    quick = {**cfg, "chase_wait_sec": wait, "chase_poll_sec": min(cfg["chase_poll_sec"], wait)}
    positions = alpaca.positions()
    managed, _ = desk.managed_book(positions, cfg)
    wanted = {(d["short_symbol"], d["long_symbol"]) for d in due}
    for s in [*managed, *cast("list[Spread]", test_trade.open_spreads(positions))]:
        if (s["short_symbol"], s["long_symbol"]) not in wanted:
            continue
        try:
            sent = close_spread(s, quick, today)
        except Exception as e:
            sent = alert(f"failed {s['short_symbol']}", f"NOT CLOSED {s['ticker']} {s['short_symbol']} / {s['long_symbol']}: {str(e)[:200]}")
        if sent:
            out.append(sent)


def close_in_time(due: list[watch.Due], cfg: dict[str, Any], today: dt.date, out: list[Alert], seconds: float) -> None:
    """close_due cut off after `seconds`, keeping the messages it already has."""
    signal.signal(signal.SIGALRM, out_of_time)
    try:
        signal.setitimer(signal.ITIMER_REAL, max(seconds, 1))
        close_due(due, cfg, today, out)
    except RunDeadline:
        names = ", ".join(f"{d['ticker']} {d['short_symbol']} / {d['long_symbol']}" for d in due)
        text = f"The run ran out of time while closing {names}: check them; the next run tries again"
        out.append(alert(text, text))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def chain(symbol: str, today: dt.date, deadline: float) -> dict[str, Any]:
    """Bid, ask, IV and delta of every option expiring in the kept window."""
    first, last = ((today + dt.timedelta(days=d)).isoformat() for d in CHAIN_DAYS)
    out: dict[str, Any] = {}
    token = None
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError(symbol)
        page = alpaca.request("GET", f"{alpaca.DATA}/v1beta1/options/snapshots/{symbol}",
                              {"feed": "indicative", "expiration_date_gte": first, "expiration_date_lte": last, "limit": 1000, "page_token": token},
                              timeout=10, retries=1)
        for name, s in (page.get("snapshots") or {}).items():
            q = s.get("latestQuote") or {}
            out[name] = {"bid": q.get("bp"), "ask": q.get("ap"), "iv": s.get("impliedVolatility"), "delta": (s.get("greeks") or {}).get("delta")}
        token = page.get("next_page_token")
        if not token:
            return out


def kept(folder: Path, name: str) -> dict[str, str]:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return {"path": str(path), "name": name}


def kept_json(folder: Path, name: str, data: object) -> dict[str, str]:
    file = kept(folder, name)
    with gzip.open(file["path"], "wt", compresslevel=6) as f:
        f.write(json.dumps(data))
    return file


def keep_day(folder: Path, cfg: dict[str, Any], today: dt.date) -> tuple[list[dict[str, str]], list[str]]:
    """Today's option chains, orders and published folder: (files, what could not be kept)."""
    files: list[dict[str, str]] = []
    failed: list[str] = []
    deadline = time.monotonic() + CHAIN_SECONDS
    with ThreadPoolExecutor(THREADS) as pool:
        jobs = {u["symbol"]: pool.submit(chain, u["symbol"], today, deadline) for u in cfg["universe"]}
    for symbol, job in jobs.items():
        try:
            files.append(kept_json(folder, f"quotes/{today}/{symbol}.json.gz", job.result()))
        except Exception:
            failed.append(symbol)
    try:
        files.append(kept_json(folder, f"orders/{today}.json.gz", alpaca.all_orders(deadline=time.monotonic() + ORDERS_SECONDS)))
    except Exception:
        failed.append("orders")
    try:
        code = kept(folder, f"code/{today}.tar.gz")
        with tarfile.open(code["path"], "w:gz") as archive:
            archive.add(ROOT, arcname="fund", filter=lambda item: None if NOT_KEPT & set(Path(item.name).parts) else item)
        files.append(code)
    except Exception:
        failed.append("code")
    return files, failed


def keep_before_the_close(cfg: dict[str, Any], now: dt.datetime, used: float) -> tuple[list[dict[str, str]], list[Alert]]:
    """Once a day, in the last half hour of trading, unless this run is already long."""
    folder = Path(os.environ.get("WORK_FOLDER", "/tmp/fund")) / "keep"
    today = now.date()
    marker = folder / f"kept-{today}"
    if used > KEEP_ONLY_WITHIN or marker.exists() or not desk.in_window(alpaca.clock(), cfg, now)[0]:
        return [], []
    files, failed = keep_day(folder, cfg, today)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    return files, [alert(f"not kept {today}", f"Could not save today's data for: {', '.join(failed)}")] if failed else []


def read_learnings() -> bool:
    """Unpacks the private copy the AWS code fetched into the downloaded code; False when there is none or it is broken."""
    try:
        learnings.unpack(Path(os.environ.get("WORK_FOLDER", "/tmp/fund")) / learnings.PACKED_NAME, ROOT)
    except Exception:
        return False
    return True


def write_tables(seconds: float, read: bool, page: bool) -> tuple[list[tuple[str, str]], str]:
    """Runs the table writer, and the page publisher when asked, as its own process, so this one's guard stays: ((kind, what went wrong), the rows read back)."""
    try:
        command = [sys.executable, "reporting/fund_tables.py", "save", *([] if read else ["without-records"]), *([] if page else ["without-page"])]
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=max(seconds, 1))
        if done.returncode:
            return [("tables", f"The tables were not written: {(done.stderr.strip().splitlines() or ['no output'])[-1][:300]}")], ""
        told = json.loads(done.stdout.strip().splitlines()[-1])
        left_out, back = told["problems"], told["stored"]
        checked = f"Stored rows checked: {back['same']} of {back['of']} the same."
    except subprocess.TimeoutExpired:
        return [("tables", "The tables were not written: the run ran out of time")], ""
    except Exception as e:
        return [("tables", f"The tables were not written: {str(e)[:200]}")], ""
    found = [("rows", f"{len(left_out)} rows were left out of the tables: {'; '.join(left_out)[:600]}")] if left_out else []
    found += [("stored", told["differences"])] if told.get("differences") else []
    return found + [(kind, told[kind]) for kind in ("history", "bill", "evaluations", "page") if told.get(kind)], checked


def tables_when_due(cfg: dict[str, Any], now: dt.datetime, used: float, test: bool, page: bool) -> tuple[list[Alert], str]:
    """On a test run, and once in each clock hour while the market is open; rows left out are told on a test run and in the day's last hour."""
    marker = Path(os.environ.get("WORK_FOLDER", "/tmp/fund")) / f"tables-{now:%Y-%m-%d-%H}"
    clock = {} if test else alpaca.clock()
    if not test and (used > KEEP_ONLY_WITHIN or marker.exists() or not clock.get("is_open")):
        return [], ""
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    last_hour = test or desk.in_window(clock, {**cfg, "trade_window_min": LAST_HOUR_MINUTES}, now)[0]
    read = read_learnings()
    unread = [] if read else [("learnings", "The learnings could not be read: the tables made from them were left as they were")]
    wrong, checked = write_tables(min(TABLE_SECONDS, RUN_SECONDS - used), read, page)
    return [alert(f"{kind} {now.date()}", problem) for kind, problem in unread + wrong if kind != "rows" or last_hour], checked


def watch_and_close(cfg: dict[str, Any], today: dt.date, closing: bool, started: float) -> tuple[list[Alert], str]:
    """Closes what is due when switched on: (alerts, what the account holds in words)."""
    seen = watch.watch()
    alerts: list[Alert] = []
    lines = [f"ALARM {alarm}" for alarm in seen["alarms"]]
    if not closing:
        lines = [f"DUE {d['ticker']} {d['rule']}: close {d['contracts']}x {d['short_symbol']} / {d['long_symbol']}" for d in seen["due"]] + lines
    elif seen["due"] and seen["market_open"]:
        close_in_time(seen["due"], cfg, today, alerts, RUN_SECONDS - (time.monotonic() - started))
    if lines:
        text = "\n".join(lines if closing else [*lines, "Closing is switched off, so no order was placed."])
        alerts.append(alert(text, text))
    state, switch = "open" if seen["market_open"] else "closed", "on" if closing else "off"
    return alerts, f"The market is {state}. Closing is {switch}. Spreads open: {seen['spreads']}."


def record(cfg: dict[str, Any], keep_quotes: bool, started: float, test: bool, page: bool) -> tuple[list[Alert], list[dict[str, str]], str]:
    """Keeps the day's data and writes the tables: (alerts, files to store, what reading the rows back showed)."""
    alerts: list[Alert] = []
    files: list[dict[str, str]] = []
    if keep_quotes:
        try:
            files, problems = keep_before_the_close(cfg, dt.datetime.now(desk.ET), time.monotonic() - started)
            alerts += problems
        except Exception as e:
            alerts.append(alert("keeping failed", f"Could not save today's data: {str(e)[:200]}"))
    checked = ""
    try:
        wrong, checked = tables_when_due(cfg, dt.datetime.now(desk.ET), time.monotonic() - started, test, page)
        alerts += wrong
    except Exception as e:
        alerts.append(alert("tables failed", f"The tables were not written: {str(e)[:200]}"))
    return alerts, files, checked


def publish(app: object) -> dict[str, Any]:
    """The publisher's whole job, on the tables alone."""
    from reporting import fund_tables, publish_page
    fund_tables.write_only_to_aws()
    problem = publish_page.publish()
    if problem:
        with contextlib.suppress(Exception):
            if not fund_tables.stored(fund_tables.database(), "fund-days"):
                return {"summary": "Nothing has been saved yet, so there is no page to publish."}
    alerts = [alert(f"page {dt.datetime.now(desk.ET).date()}", problem)] if problem else []
    return {"mail": alerts, "summary": problem or ("The page was published." if app else "No page is set to be published.")}


def tasks(test: bool, job: str = "") -> dict[str, Any]:
    started = time.monotonic()
    settings = json.loads((ROOT / "cloud/settings.json").read_text())
    if job == "publish":
        return publish(settings.get("page_app"))
    cfg, now = desk.cfg_load(), dt.datetime.now(desk.ET)
    alerts, held = ([], "") if job == "record" else watch_and_close(cfg, now.date(), settings.get("close") is True, started)
    if job == "watch":
        return {"mail": alerts, "summary": f"The exit watcher works. {held}"}
    more, files, checked = record(cfg, settings.get("keep_quotes") is True, started, test, not job)
    done = {"mail": alerts + more, "files": files, "summary": f"{held} {checked}".strip()}
    return done | {"saved": bool(checked)} if job else done


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["schedule" | "test" as mode, *job] if job in ([], ["watch"], ["record"], ["publish"]):
            pass
        case _:
            sys.exit(__doc__)
    if job != ["publish"]:
        allow_only_exits()
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = tasks(mode == "test", *job)
    except alpaca.AlpacaError as problem:
        sys.exit(watch.refusal(problem))
    print(json.dumps(result))
