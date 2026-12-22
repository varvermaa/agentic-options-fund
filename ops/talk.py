#!/usr/bin/env python3
"""Messages between the portfolio manager and the seats (docs/ops/protocol.md): one task file out, one JSON reply back.

  python3 ops/talk.py ask <seat> '<json>'   # writes state/talk/<id>.md (all of tier 1 + the task); prints the prompt to send
  python3 ops/talk.py reply [<file>]        # validates a reply (stdin or file), files it, writes the ledger entry, logs the session
  python3 ops/talk.py say <id> <text>       # logs a follow-up on a thread (2 at most, then ask a fresh agent)
  python3 ops/talk.py open                  # tasks without a final reply
  python3 ops/talk.py show <id>             # the thread
"""
import datetime as dt
import json
import os
import re
import sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(HERE, "ops")]
import docs  # noqa: E402
import metrics  # noqa: E402

TALK = os.path.join(HERE, "state", "talk")
ET = ZoneInfo("America/New_York")
STATUS = ("done", "question", "blocked")
TASK_KEYS = {"goal", "done_when", "context", "limits", "answer", "scenario"}
MAX_REPLY, MAX_FOLLOW_UPS = 4000, 2


def _now():
    return dt.datetime.now(ET)


def _path(tid):
    if not re.fullmatch(r"[\w-]+", str(tid)):
        raise ValueError(f"bad task id {tid!r}")
    return os.path.join(TALK, f"{tid}.json")


def load(tid):
    try:
        with open(_path(tid)) as f:
            return json.load(f)
    except OSError:
        raise ValueError(f"no task {tid!r}; see `python3 ops/talk.py open`")


def _save(t):
    os.makedirs(TALK, exist_ok=True)
    with open(_path(t["id"]), "w") as f:
        json.dump(t, f, indent=1)


def ask(seat, task):
    if seat not in docs.SEATS or seat in ("portfolio-manager", "crowd-panel"):
        raise ValueError(f"cannot send a task to {seat!r} (the crowd panel answers its own brief)")
    bad = [f"unknown key '{k}'" for k in task if k not in TASK_KEYS]
    bad += [f"'{k}' is missing" for k in ("goal", "done_when", "answer") if not task.get(k)]
    if bad:
        raise ValueError("; ".join(bad))
    base = tid = f"T{_now():%m%d-%H%M}-{seat}"
    n = 1
    while os.path.exists(_path(tid)):
        n += 1
        tid = f"{base}-{n}"
    t = {"id": tid, "to": seat, "asked": _now().isoformat(timespec="seconds"), "task": task, "thread": []}
    _save(t)
    body = "\n".join(f"{k.upper()}: {v if isinstance(v, str) else json.dumps(v)}" for k, v in task.items())
    path = os.path.join(TALK, f"{tid}.md")
    with open(path, "w") as f:
        f.write(f"{docs.boot(seat)}\n==== YOUR TASK {tid} (from portfolio-manager) ====\n{body}\nREPLY: the JSON object in the team protocol, id {tid}.\n")
    return tid, f"Read {path}. It holds your card, the team protocol and your task. Do the task and reply as the protocol says."


def missing_sources(evidence):
    """Cited files that do not exist, or lines past the end of one. Commands and urls are left to the reader."""
    out = []
    for e in evidence:
        s = str(e.get("source", ""))
        m = re.fullmatch(r"`?(/?[\w.*/-]+\.(?:py|md|json|jsonl|sh|csv))(?::(\d+)(?:-\d+)?)?`?", s.strip())
        if not m or "*" in s:
            continue
        p = m.group(1) if m.group(1).startswith("/") else os.path.join(HERE, m.group(1))
        if not os.path.isfile(p):
            out.append(f"source not found: {s}")
        elif m.group(2) and int(m.group(2)) > sum(1 for _ in open(p, errors="ignore")):
            out.append(f"source line is past the end of the file: {s}")
    return out


def problems(r, t):
    out = [f"'{k}' is missing" for k in ("status", "evidence", "assumed", "against", "answer", "check", "confidence", "files_read", "next_time") if k not in r]
    if out:
        return out
    if r["status"] not in STATUS:
        out.append(f"status must be one of {', '.join(STATUS)}")
    if not isinstance(r["evidence"], list) or not all(isinstance(e, dict) and e.get("claim") and e.get("source") for e in r["evidence"]):
        out.append("each evidence item needs a claim and a source; unsourced claims go in 'assumed'")
    else:
        out += missing_sources(r["evidence"])
    out += [f"'{k}' must be a list" for k in ("assumed", "files_read") if not isinstance(r[k], list)]
    if isinstance(r["confidence"], bool) or not isinstance(r["confidence"], (int, float)) or not 0 <= r["confidence"] <= 100:
        out.append("confidence must be a number from 0 to 100")
    if r["status"] == "done":
        if not r["evidence"]:
            out.append("a 'done' reply needs evidence")
        if not str(r["against"]).strip() or not str(r["check"]).strip():
            out.append("'against' and 'check' cannot be empty when done")
        want = t["task"]["answer"]
        want = list(want) if isinstance(want, (list, dict)) else re.split(r"[,\s]+", want.strip()) if re.fullmatch(r"[\w, ]+", want) and "," in want else []
        out += [f"answer lacks '{k}'" for k in want if not isinstance(r["answer"], dict) or k not in r["answer"]]
    elif not r.get("ask"):
        out.append(f"a '{r['status']}' reply needs 'ask': what you need")
    if len(json.dumps(r)) > MAX_REPLY:
        out.append(f"reply is over {MAX_REPLY} characters: put detail in a file and give its path")
    return out


def _line(v, n=400):
    v = " ".join(str(v).split())
    return v if len(v) <= n else v[:n - 3] + "..."


def ledger_entry(t, r, day):
    result = {"done": "success", "question": "pending", "blocked": "failure"}[r["status"]]
    return (f"\n### {day} - {_line(t['task']['goal'], 160)} ({t['id']})\n"
            f"- Scenario: {_line(t['task'].get('scenario', 'n/a'))}\n"
            f"- Files read: {', '.join(map(str, r['files_read'])) or 'none'}\n"
            f"- Answer: {_line(json.dumps(r['answer']))}\n"
            f"- Against: {_line(r['against'], 240)}\n"
            f"- Outcome: {result} (confidence {r['confidence']:g}; {_line(r['check'], 200)})\n"
            f"- Next time: {_line(r['next_time'], 240)}\n")


def reply(r):
    t = load(r.get("id"))
    if any(m["from"] == t["to"] and m["reply"]["status"] == "done" for m in t["thread"]):
        raise ValueError(f"{t['id']} already has a final reply")
    bad = problems(r, t)
    if bad:
        raise ValueError("; ".join(bad))
    now = _now()
    last = t["thread"][-1]["at"] if t["thread"] else t["asked"]
    t["thread"].append({"from": t["to"], "at": now.isoformat(timespec="seconds"), "reply": r})
    _save(t)
    with open(os.path.join(HERE, "seats", t["to"], "LEDGER.md"), "a") as f:
        f.write(ledger_entry(t, r, now.date().isoformat()))
    metrics.log_session(t["to"], "llm", r["status"] != "blocked", (now - dt.datetime.fromisoformat(last)).total_seconds(), f"{t['id']} {r['status']}")
    return t


def say(tid, text):
    t = load(tid)
    if sum(m["from"] == "portfolio-manager" for m in t["thread"]) >= MAX_FOLLOW_UPS:
        raise ValueError(f"{MAX_FOLLOW_UPS} follow-ups used: send a new `ask` to a fresh agent with everything known so far")
    t["thread"].append({"from": "portfolio-manager", "at": _now().isoformat(timespec="seconds"), "text": text})
    _save(t)


def open_tasks():
    out = []
    for f in sorted(os.listdir(TALK)) if os.path.isdir(TALK) else []:
        if f.endswith(".json"):
            t = load(f[:-5])
            last = [m["reply"]["status"] for m in t["thread"] if m["from"] == t["to"]][-1:]
            if last != ["done"]:
                out.append(f"{t['id']} {(last or ['no reply'])[0]}: {_line(t['task']['goal'], 100)}")
    return out


def main(a):
    try:
        if a[:1] == ["ask"] and len(a) == 3:
            print("\n".join(ask(a[1], json.loads(a[2]))))
        elif a[:1] == ["reply"]:
            text = open(a[1]).read() if len(a) > 1 else sys.stdin.read()
            t = reply(json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text)))
            print(f"filed {t['id']}: ledger and session log written")
        elif a[:1] == ["say"] and len(a) > 2:
            say(a[1], " ".join(a[2:]))
        elif a[:1] == ["open"]:
            print("\n".join(open_tasks()) or "no open tasks")
        elif a[:1] == ["show"] and len(a) == 2:
            print(json.dumps(load(a[1]), indent=1))
        else:
            sys.exit(__doc__)
    except ValueError as e:   # JSON errors included
        sys.exit(f"rejected: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
