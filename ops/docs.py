#!/usr/bin/env python3
"""DUET_FIN docs system: small files with headers, per-seat reading maps, and the self-evolving APPENDIX.md.

Every doc under docs/ and seats/ starts with a header (front-matter):
  id, title, owner, audience (seats or "all"), read_when, updated, summary; optional max_lines, pinned.

  python3 ops/docs.py build        # lint, learn from ledgers, rewrite the seats' reading maps and APPENDIX.md
  python3 ops/docs.py check        # lint only; exit 1 on problems (the tests run this)
  python3 ops/docs.py rotate       # move old ledger entries to seats/<seat>/archive/<YYYY-MM>.md
  python3 ops/docs.py map <seat>   # print one seat's reading map
  python3 ops/docs.py boot <seat>  # tier 1 in one go: role card, last 3 ledger entries, charter
  python3 ops/docs.py tail <seat> [n]  # last n ledger entries (default 3)

How the appendix evolves: every ledger entry lists "Files read:". A seat that reads a doc outside its
audience 3+ times in 30 days is added to that doc's audience (so it shows in that seat's reading map),
logged in ops/docs_changes.jsonl. Docs nobody reads for 30 days, oversized files and stale files are
listed for the portfolio manager to merge, split or prune.
"""
import datetime as dt
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEATS = ["portfolio-manager", "quant-researcher", "risk-manager", "event-analyst",
         "code-engineer", "execution-trader", "crowd-panel", "data-analyst", "data-engineer", "data-scientist"]
REQUIRED = ["id", "title", "owner", "audience", "read_when", "updated", "summary"]
LIMITS = {"ROLE.md": 80, "LEDGER.md": 150, "history.md": 120}
BOOT_DOCS = ["docs/fund/charter.md"]   # read by every seat at boot, so not repeated in reading maps
GENERATED = {"APPENDIX.md"}
DEFAULT_LIMIT, LESSON_LIMIT, RECORD_LIMIT = 100, 25, 80
READS_TO_ADD, WINDOW, KEEP_ENTRIES = 3, 30, 8
MAP_START, MAP_END = "<!-- reading-map:start -->", "<!-- reading-map:end -->"
ENTRY = re.compile(r"^### (\d{4}-\d{2}-\d{2})\b")
AREAS = [("docs/fund", "Fund"), ("docs/rules", "Rules"), ("docs/playbook", "Playbook"),
         ("docs/research", "Research"), ("docs/ops", "Operations"), ("docs/lessons", "Lessons")]


def rel(p):
    return os.path.relpath(p, HERE)


def parse(path):
    text = open(path).read()
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, text
    meta = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            v = [x.strip() for x in v[1:-1].split(",") if x.strip()]
        elif v in ("true", "false"):
            v = v == "true"
        elif v.isdigit():
            v = int(v)
        meta[k.strip()] = v
    return meta, text[end + 5:]


def write_meta(path, meta, body):
    out = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            v = "[" + ", ".join(v) + "]"
        elif isinstance(v, bool):
            v = "true" if v else "false"
        out.append(f"{k}: {v}")
    open(path, "w").write("\n".join(out) + "\n---\n" + body)


def doc_paths():
    out = []
    for pat in ("docs/**/*.md", "seats/*/*.md", "seats/*/archive/*.md", "AGENT.md"):
        out += glob.glob(os.path.join(HERE, pat), recursive=True)
    return sorted(set(out))


def lines_of(path):
    return open(path).read().rstrip("\n").count("\n") + 1


def limit_for(path, meta):
    if meta and meta.get("max_lines"):
        return int(meta["max_lines"])
    base = os.path.basename(path)
    if base in LIMITS and "/archive/" not in path:
        return LIMITS[base]
    return LESSON_LIMIT if "/lessons/" in path else DEFAULT_LIMIT


def audience(meta):
    a = meta.get("audience") or []
    return [a] if isinstance(a, str) else list(a)


# ---------------------------------------------------------------- lint
def check():
    problems, ids = [], {}
    for p in doc_paths():
        meta, body = parse(p)
        r = rel(p)
        if meta is None:
            problems.append(f"{r}: no header (front-matter)")
            continue
        problems += [f"{r}: header lacks '{k}'" for k in REQUIRED if k not in meta]
        problems += [f"{r}: unknown audience '{a}'" for a in audience(meta) if a != "all" and a not in SEATS]
        if meta.get("owner") not in SEATS:
            problems.append(f"{r}: unknown owner '{meta.get('owner')}'")
        if meta.get("id") in ids:
            problems.append(f"{r}: id '{meta['id']}' also used by {ids[meta['id']]}")
        ids[meta.get("id")] = r
        n, lim = lines_of(p), limit_for(p, meta)
        if n > lim:
            problems.append(f"{r}: {n} lines, limit {lim} (split it; for a ledger run rotate)")
        for ref in re.findall(r"`([\w./-]+\.md)`", body) + re.findall(r"\]\(([\w./-]+\.md)\)", body):
            if ref not in GENERATED and not os.path.exists(os.path.join(HERE, ref)):
                problems.append(f"{r}: points to missing {ref}")
    for p in glob.glob(os.path.join(HERE, "sprints", "*.md")) + glob.glob(os.path.join(HERE, "meetings", "*.md")):
        if lines_of(p) > RECORD_LIMIT:
            problems.append(f"{rel(p)}: {lines_of(p)} lines, limit {RECORD_LIMIT}")
    for s in SEATS:
        for f in ("ROLE.md", "LEDGER.md", "history.md"):
            if not os.path.exists(os.path.join(HERE, "seats", s, f)):
                problems.append(f"seats/{s}/{f}: missing")
        ag = os.path.join(HERE, ".claude", "agents", f"{s}.md")
        if s != "portfolio-manager" and (not os.path.exists(ag) or f"seats/{s}/ROLE.md" not in open(ag).read()):
            problems.append(f".claude/agents/{s}.md: missing or does not boot from seats/{s}/ROLE.md")
    return problems


# ---------------------------------------------------------------- learning from ledgers
def ledger_files(seat):
    return [p for p in [os.path.join(HERE, "seats", seat, "LEDGER.md")]
            + sorted(glob.glob(os.path.join(HERE, "seats", seat, "archive", "*.md"))) if os.path.exists(p)]


def usage(today, window=WINDOW):
    """{(doc path, seat): times listed under 'Files read:' in ledger entries of the last `window` days}."""
    counts = {}
    for s in SEATS:
        for f in ledger_files(s):
            day = None
            for line in open(f):
                m = ENTRY.match(line)
                if m:
                    day = dt.date.fromisoformat(m.group(1))
                    continue
                if day and line.strip().lower().startswith("- files read:") and 0 <= (today - day).days <= window:
                    for ref in re.split(r"[,\s]+", line.split(":", 1)[1]):
                        ref = ref.strip("`.;()")
                        if ref.endswith(".md"):
                            counts[(ref, s)] = counts.get((ref, s), 0) + 1
    return counts


def fund_age(today):
    days = []
    for s in SEATS:
        for f in ledger_files(s):
            days += [dt.date.fromisoformat(m.group(1)) for m in map(ENTRY.match, open(f)) if m]
    return (today - min(days)).days if days else 0


def evolve(counts, today):
    changes, by_path = [], {rel(p): p for p in doc_paths()}
    for (ref, seat), n in sorted(counts.items()):
        p = by_path.get(ref)
        if not p or n < READS_TO_ADD or ref.startswith("seats/"):
            continue
        meta, body = parse(p)
        if meta is None:
            continue
        aud = audience(meta)
        if "all" in aud or seat in aud:
            continue
        meta["audience"] = aud + [seat]
        write_meta(p, meta, body)
        changes.append({"date": today.isoformat(), "doc": ref, "added_seat": seat, "reads_30d": n})
    if changes:
        with open(os.path.join(HERE, "ops", "docs_changes.jsonl"), "a") as f:
            for c in changes:
                f.write(json.dumps(c) + "\n")
    return changes


# ---------------------------------------------------------------- reading maps
def reading_map(seat):
    rows = []
    for p in doc_paths():
        r = rel(p)
        if r.startswith("seats/") or r == "AGENT.md" or r.startswith("docs/lessons/") or r in BOOT_DOCS:
            continue
        meta, _ = parse(p)
        if meta and ("all" in audience(meta) or seat in audience(meta)):
            rows.append(f"- `{r}`: {meta['read_when']}")
    lessons = [rel(p) for p in doc_paths() if rel(p).startswith("docs/lessons/L")
               and seat in audience(parse(p)[0] or {})]
    if lessons:
        rows.append(f"- Lessons for you ({len(lessons)}): listed in `APPENDIX.md` under Lessons; read before changing an approach")
    rows.append("- Anything else: search `APPENDIX.md` by 'Read when'; never open a whole folder")
    return rows


def write_map(seat):
    p = os.path.join(HERE, "seats", seat, "ROLE.md")
    if not os.path.exists(p):
        return
    t = open(p).read()
    if MAP_START not in t:
        return
    head, rest = t.split(MAP_START, 1)
    tail = rest.split(MAP_END, 1)[1] if MAP_END in rest else "\n"
    new = head + MAP_START + "\n" + "\n".join(reading_map(seat)) + "\n" + MAP_END + tail
    if new != t:
        open(p, "w").write(new)


# ---------------------------------------------------------------- ledger rotation
def rotate():
    moved = []
    for s in SEATS:
        p = os.path.join(HERE, "seats", s, "LEDGER.md")
        if not os.path.exists(p) or lines_of(p) <= LIMITS["LEDGER.md"] - 20:
            continue
        text = open(p).read()
        parts = re.split(r"(?m)^(?=### \d{4}-\d{2}-\d{2})", text)
        head, entries = parts[0], parts[1:]
        old, keep = entries[:-KEEP_ENTRIES], entries[-KEEP_ENTRIES:]
        for e in old:
            month = ENTRY.match(e).group(1)[:7]
            ap = os.path.join(HERE, "seats", s, "archive", f"{month}.md")
            os.makedirs(os.path.dirname(ap), exist_ok=True)
            if not os.path.exists(ap):
                write_meta(ap, {"id": f"seats.{s}.archive.{month}", "title": f"{s} ledger archive {month}",
                                "owner": s, "audience": list(dict.fromkeys([s, "portfolio-manager"])),
                                "read_when": f"looking for {s} work from {month}", "updated": dt.date.today().isoformat(),
                                "summary": f"Older {s} ledger entries from {month}.", "max_lines": 400}, "")
            with open(ap, "a") as f:
                f.write(e if e.endswith("\n") else e + "\n")
        open(p, "w").write(head + "".join(keep))
        moved.append((s, len(old)))
    return moved


# ---------------------------------------------------------------- the appendix
def first_doc_line(path):
    try:
        src = open(path).read()
    except OSError:
        return ""
    m = re.search(r'"""(.*?)(\n|""")', src, re.S)
    return m.group(1).strip() if m else ""


def write_appendix(today, counts, changes, problems):
    metas = {rel(p): parse(p)[0] or {} for p in doc_paths()}
    reads = {}
    for (ref, _), n in counts.items():
        reads[ref] = reads.get(ref, 0) + n
    try:
        levels = {k: v["level"] for k, v in json.load(open(os.path.join(HERE, "ops", "scorecard.json")))["seats"].items()}
    except (OSError, KeyError, ValueError):
        levels = {}
    L = [f"# DUET_FIN appendix (generated {today.isoformat()} by `ops/docs.py build`; edit file headers, not this page)", "",
         "You start fresh on every task. **Tier 1, always:** your `seats/<you>/ROLE.md`, the last 3 entries of",
         "your `seats/<you>/LEDGER.md`, and `docs/fund/charter.md`. **Tier 2, only when the task needs it:** find",
         "the file below by *Read when*. **Tier 3, deep reference:** code and data, listed at the end. Never open a",
         "whole folder. List the files you opened under *Files read:* in your ledger entry; this page learns from it.", "",
         "## Seats", "| Seat | Level (model:effort) | Card | Ledger |", "|---|---|---|---|"]
    for s in SEATS:
        lp = os.path.join(HERE, "seats", s, "LEDGER.md")
        L.append(f"| {s} | {levels.get(s, 'main session (opus)')} | `seats/{s}/ROLE.md` | "
                 f"{lines_of(lp) if os.path.exists(lp) else 0} lines |")
    for prefix, name in AREAS:
        docs = sorted(r for r in metas if r.startswith(prefix + "/"))
        if not docs:
            continue
        L += ["", f"## {name}"]
        if prefix == "docs/lessons":
            for r in docs:
                m = metas[r]
                L.append(f"- `{r}`: {m.get('summary', '')} *(for: {', '.join(audience(m))})*")
            continue
        L += ["| File | Read when | For | Lines | Reads 30d |", "|---|---|---|---|---|"]
        for r in docs:
            m = metas[r]
            aud = ", ".join(audience(m)) if "all" not in audience(m) else "all"
            L.append(f"| `{r}` | {m.get('read_when', '')} | {aud} | {lines_of(os.path.join(HERE, r))} | {reads.get(r, 0)} |")
    sprints = sorted(glob.glob(os.path.join(HERE, "sprints", "sprint-*.md")))
    meets = sorted(p for p in glob.glob(os.path.join(HERE, "meetings", "*.md")))
    L += ["", "## Records (read only the ones you need)",
          f"- Current sprint: `{rel(sprints[-1])}`" if sprints else "- No sprint yet",
          "- Recent standups: " + (", ".join(f"`{rel(p)}`" for p in meets[-5:]) if meets else "none yet"),
          "- Seat ledgers and archives: `seats/<seat>/LEDGER.md`, `seats/<seat>/archive/`"]
    L += ["", "## Tier 3: code and data", "| File | What |", "|---|---|"]
    code = ["run_daily.py", "run_desk.py", "allocate.py", "pack.py"] + sorted(rel(p) for p in glob.glob(os.path.join(HERE, "antpaper", "*.py"))
                                                           if not p.endswith("__init__.py")) \
        + sorted(rel(p) for p in glob.glob(os.path.join(HERE, "ops", "*.py"))) \
        + sorted(rel(p) for p in glob.glob(os.path.join(HERE, "research", "*.py"))) \
        + sorted(rel(p) for p in glob.glob(os.path.join(HERE, "tests", "*.py")))
    for c in code:
        if os.path.exists(os.path.join(HERE, c)):
            L.append(f"| `{c}` | {first_doc_line(os.path.join(HERE, c))[:110]} |")
    L += ["| `config.json`, `sleeves/*.json` | Rule settings (ANT base; sleeve overrides) |",
          "| `state/**/state.json`, `decisions.jsonl`, `rewards.jsonl`, `playbook.json` | Each sleeve's book, decision log, rewards, learned playbook |",
          "| `research/backtest_results_*.json` | Backtest tables |"]
    age = fund_age(today)
    unused = [r for r in metas if r.startswith("docs/") and not r.startswith("docs/lessons/")
              and reads.get(r, 0) == 0 and not metas[r].get("pinned")]
    stale = [r for r in metas if r.startswith("docs/") and str(metas[r].get("updated", "9999")) < (today - dt.timedelta(days=90)).isoformat()]
    L += ["", "## Health (for the portfolio manager)"]
    L += [f"- Problem: {p}" for p in problems] or ["- Lint: no problems"]
    L += [f"- Auto-change: added {c['added_seat']} to `{c['doc']}` ({c['reads_30d']} reads in 30 days)" for c in changes]
    if age >= WINDOW:
        L += [f"- Unread for {WINDOW} days (merge or prune?): " + (", ".join(f"`{r}`" for r in unused) or "none")]
    else:
        L += [f"- Read-tracking: fund is {age} days old; unread-file review starts at {WINDOW} days"]
    if stale:
        L += ["- Not updated in 90 days (still true?): " + ", ".join(f"`{r}`" for r in stale)]
    open(os.path.join(HERE, "APPENDIX.md"), "w").write("\n".join(L) + "\n")


def entries(seat):
    p = os.path.join(HERE, "seats", seat, "LEDGER.md")
    return re.split(r"(?m)^(?=### \d{4}-\d{2}-\d{2})", open(p).read())[1:] if os.path.exists(p) else []


def tail(seat, n=3):
    return "".join(entries(seat)[-n:]).rstrip("\n")


def boot(seat):
    """Tier 1 for a seat in one read: its role card, its last 3 ledger entries, the charter (no headers)."""
    if seat not in SEATS:
        raise SystemExit(f"unknown seat {seat!r}; seats: {', '.join(SEATS)}")
    role = parse(os.path.join(HERE, "seats", seat, "ROLE.md"))[1].strip()
    charter = parse(os.path.join(HERE, BOOT_DOCS[0]))[1].strip()
    return (f"{role}\n\n==== your last 3 ledger entries (seats/{seat}/LEDGER.md) ====\n{tail(seat) or '(none yet)'}"
            f"\n\n==== {BOOT_DOCS[0]} ====\n{charter}\n")


def build(today=None):
    today = today or dt.date.today()
    counts = usage(today)
    changes = evolve(counts, today)
    for s in SEATS:
        write_map(s)
    problems = check()
    write_appendix(today, counts, changes, problems)
    return problems, changes


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "check":
        probs = check()
        print("\n".join(probs) or "docs: no problems")
        sys.exit(1 if probs else 0)
    elif cmd == "rotate":
        print(rotate() or "no ledger needed rotating")
    elif cmd == "map":
        print("\n".join(reading_map(sys.argv[2])))
    elif cmd == "boot":
        print(boot(sys.argv[2]))
    elif cmd == "tail":
        print(tail(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3))
    else:
        probs, ch = build()
        print(f"APPENDIX.md rebuilt; {len(probs)} problem(s); {len(ch)} auto-change(s)")
        for p in probs:
            print(" -", p)
