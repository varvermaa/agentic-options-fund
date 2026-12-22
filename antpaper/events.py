#!/usr/bin/env python3
"""Event calendar check for desk candidates (rule D8, the date part). Deterministic: events.json in, vetoes out.

  python3 antpaper/events.py check <TICKER> <EXPIRY>
  python3 antpaper/events.py earnings <TICKER> <DATE> confirmed|estimated <source>
  python3 antpaper/events.py event <TICKER|MACRO> <DATE> <kind> <source>     # company event = veto, MACRO = no clustering
The event-analyst looks dates up and records them here; this code decides what they mean.
"""
import datetime as dt
import json
import os
import sys

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "events.json")


def load(path=PATH):
    with open(path) as f:
        return json.load(f)


def check(ticker, expiry, today, cal, open_spreads=0):
    """Returns (vetoes, unknown). Company event before expiry: veto. Macro date within macro_days: veto a second
    open spread. An earnings date that is missing, stale or only estimated to fall after expiry is unknown."""
    exp, veto, unknown = dt.date.fromisoformat(expiry), [], []
    for e in cal["events"]:
        d = dt.date.fromisoformat(e["date"])
        if e["ticker"] == ticker and today <= d <= exp:
            veto.append(f"{e['kind']} on {d} is before expiry")
        if e["ticker"] == "MACRO" and 0 <= (d - today).days <= cal["macro_days"] and open_spreads:
            veto.append(f"{e['kind']} on {d}: no second spread within {cal['macro_days']} days of a macro release")
    if not any(e["ticker"] == "MACRO" and dt.date.fromisoformat(e["date"]) >= today for e in cal["events"]):
        unknown.append("macro calendar is empty or out of date")
    if ticker not in cal["no_earnings"]:
        r = cal["earnings"].get(ticker)
        if r and today <= dt.date.fromisoformat(r["date"]) <= exp:
            veto.append(f"earnings {r['date']} ({'confirmed' if r['confirmed'] else 'estimated'}) before expiry")
        elif not r or not r["confirmed"] or dt.date.fromisoformat(r["date"]) < today \
                or (today - dt.date.fromisoformat(r["checked"])).days > cal["max_age_days"]:
            unknown.append(f"{ticker} earnings date is not confirmed")
    return veto, unknown


if __name__ == "__main__":
    a, cal = sys.argv[1:], load()
    if a[:1] == ["check"] and len(a) == 3:
        v, u = check(a[1], a[2], dt.date.today(), cal)
        print(json.dumps({"veto": v, "unknown": u}))
    elif a[:1] == ["earnings"] and len(a) >= 5 and a[3] in ("confirmed", "estimated"):
        cal["earnings"][a[1]] = {"date": str(dt.date.fromisoformat(a[2])), "confirmed": a[3] == "confirmed", "checked": str(dt.date.today()), "source": " ".join(a[4:])}
        json.dump(cal, open(PATH, "w"), indent=1)
    elif a[:1] == ["event"] and len(a) >= 5:
        cal["events"].append({"ticker": a[1], "date": str(dt.date.fromisoformat(a[2])), "kind": a[3], "source": " ".join(a[4:])})
        json.dump(cal, open(PATH, "w"), indent=1)
    else:
        sys.exit(__doc__)
