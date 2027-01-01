"""Just before a new trade goes out: both legs quoted again, refused unless fresh and complete; closes never come here."""
import datetime as dt
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple, cast

from contracts.contract import Candidate, DataCheckRow, Right
from trading import alpaca, data, vrp

CHECKS_FILE = Path(__file__).resolve().parent.parent / "records/data_checks.jsonl"


class Leg(NamedTuple):
    bid: float
    ask: float
    delta: float | None
    age: float | None


UNQUOTED = Leg(0.0, 0.0, None, None)


def age_of(stamp: object, now: dt.datetime) -> float | None:
    """Seconds since an Alpaca time, which may end in Z and carry nanoseconds; a future time is no age at all."""
    try:
        then = dt.datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return round(max((now - (then if then.tzinfo else then.replace(tzinfo=dt.UTC))).total_seconds(), 0.0), 3)


def fetch(symbols: list[str]) -> dict[str, Leg]:
    reply = alpaca.request("GET", alpaca.DATA + "/v1beta1/options/snapshots", {"symbols": ",".join(symbols), "feed": "indicative"})
    now, found = dt.datetime.now(dt.UTC), {}
    for symbol, snapshot in (reply.get("snapshots") or {}).items():
        quote, delta = snapshot.get("latestQuote") or {}, (snapshot.get("greeks") or {}).get("delta")
        found[symbol] = Leg(float(quote.get("bp") or 0), float(quote.get("ap") or 0), delta, age_of(quote.get("t"), now))
    return found


def faults(side: str, leg: Leg, limit: float, needs_delta: bool) -> list[tuple[str, str]]:
    """(what failed, in words) for one leg."""
    found = [(f"{side} {name}", f"the {side} leg has no {name}") for name, value in (("bid", leg.bid), ("ask", leg.ask)) if value <= 0]
    if needs_delta and leg.delta is None:
        found.append((f"{side} delta", f"the {side} leg has no delta"))
    if leg.age is None:
        found.append((f"{side} quote time", f"the {side} quote has no time (limit {limit:g} s)"))
    elif leg.age > limit:
        found.append((f"{side} quote too old", f"the {side} quote is {leg.age:.1f} s old, limit {limit:g} s"))
    return found


def keep(row: DataCheckRow) -> None:
    """Appends one permanent row; never raises, so no record can stop a trade or an exit."""
    try:
        CHECKS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with CHECKS_FILE.open("a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception as problem:
        print(f"data check not recorded: {problem}", file=sys.stderr)


def at_fresh_prices(c: Candidate, short: Leg, long: Leg, cfg: dict[str, Any]) -> tuple[Candidate | None, str]:
    """The screened spread rebuilt at these quotes by the screen's own rules, or why it no longer passes them."""
    delta = cast("float", short.delta)
    if not vrp.delta_ok(delta, cfg):
        return None, f"at fresh quotes the sold delta {delta:.2f} is outside the screen's {cfg['short_delta_min']}-{cfg['short_delta_max']}"
    right: Right = "P" if c["strategy"] == "BULL_PUT_SPREAD" else "C"
    figures = vrp.priced({"bid": short.bid, "ask": short.ask}, {"bid": long.bid, "ask": long.ask}, delta, right, c["short_strike"], c["width"], cfg)
    if figures is None:
        return None, (f"at fresh quotes (sold {short.bid:g}/{short.ask:g}, bought {long.bid:g}/{long.ask:g}) the spread fails the screen: "
                      "minimum bid, bid-ask width or minimum credit")
    return cast("Candidate", {**c, **figures}), ""


def list_coverage(ticker: str, cfg: dict[str, Any], today: dt.date) -> tuple[int, int] | tuple[None, None]:
    """(options with open contracts the exchange lists where the screen looked, how many a snapshot lacks); Nones when either cannot be read."""
    try:
        span = alpaca.snapshot_expiries(today, alpaca.desk_fetch_settings(cfg))
        held = [row["symbol"] for row in alpaca.contracts(ticker, *span)
                if float(row.get("open_interest") or 0) > 0 and (m := data.OCC.match(row["symbol"])) and m.group(1) == ticker]
        arrived = alpaca.option_snapshots(ticker, *span)
        return len(held), sum(symbol not in arrived for symbol in held)
    except Exception:
        return None, None


def recheck(c: Candidate, cfg: dict[str, Any], screened: Mapping[str, Any], today: dt.date) -> tuple[Candidate | None, list[str]]:
    """(the candidate at fresh prices, []) or (None, why); every check is recorded with what the day's screen of the ticker received."""
    limit, (on_the_list, not_arrived) = cfg["max_quote_age_sec"], list_coverage(c["ticker"], cfg, today)
    try:
        legs = fetch([c["short_symbol"], c["long_symbol"]])
        short, long = legs.get(c["short_symbol"], UNQUOTED), legs.get(c["long_symbol"], UNQUOTED)
        found = faults("sold", short, limit, True) + faults("bought", long, limit, False)
    except Exception as problem:
        short, long = UNQUOTED, UNQUOTED
        found = [("quotes not fetched", f"the quotes could not be fetched: {type(problem).__name__}")]
    keep({"date": today.isoformat(), "time": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "ticker": c["ticker"], "short_age": short.age,
          "long_age": long.age, "missing": [what for what, _ in found], "options_listed": on_the_list,
          "options_missing": not_arrived,
          "options_received": int(screened.get("options_received", 0)),
          "options_incomplete": int(screened.get("options_incomplete", 0)), "passed": not found})
    if found:
        return None, ["the market data is not fresh and complete: " + "; ".join(words for _, words in found)]
    fresh, why = at_fresh_prices(c, short, long, cfg)
    return fresh, [why] if why else []
