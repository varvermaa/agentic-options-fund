"""Docs system tests: headers and limits, the self-evolving appendix, ledger rotation, boot, fund report."""
import datetime as dt
import importlib.util
import json
import os
import shutil

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = dt.date(2026, 12, 28)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tmp_docs(tmp_path):
    """A copy of the docs tree with ops/docs.py pointed at it, so tests never touch the real files."""
    for d in ("docs", "seats", ".claude/agents", "sprints", "meetings"):
        if os.path.isdir(os.path.join(HERE, d)):
            shutil.copytree(os.path.join(HERE, d), tmp_path / d)
    os.makedirs(tmp_path / "ops", exist_ok=True)
    for f in ("ops/scorecard.json",):
        shutil.copy(os.path.join(HERE, f), tmp_path / f)
    docs = load("docs_under_test", "ops/docs.py")
    docs.HERE = str(tmp_path)
    return docs


def add_entry(path, day, files):
    with open(path, "a") as f:
        f.write(f"\n### {day.isoformat()} - test task\n- Scenario: n/a\n- Files read: {files}\n"
                "- Steps: read the file.\n- Outcome: success\n- Next time: same.\n")


def test_repo_docs_pass_lint():
    docs = load("docs_repo", "ops/docs.py")
    assert docs.check() == []


def test_build_is_idempotent(tmp_path):
    docs = tmp_docs(tmp_path)
    docs.build(DAY)
    first = {p: open(p).read() for p in docs.doc_paths() + [str(tmp_path / "APPENDIX.md")]}
    docs.build(DAY)
    second = {p: open(p).read() for p in docs.doc_paths() + [str(tmp_path / "APPENDIX.md")]}
    assert first == second
    rows = "\n".join(docs.reading_map("risk-manager"))
    assert "`docs/rules/exits.md`" in rows and "`docs/rules/learning.md`" not in rows   # map follows audiences
    assert "charter.md" not in rows and "protocol.md" not in rows                        # boot docs not repeated


def test_reads_outside_audience_evolve_the_map(tmp_path):
    docs = tmp_docs(tmp_path)
    led = tmp_path / "seats" / "event-analyst" / "LEDGER.md"
    for i in range(3):
        add_entry(led, DAY - dt.timedelta(days=i), "`docs/rules/entry.md`, docs/fund/team.md")
    add_entry(led, DAY - dt.timedelta(days=45), "docs/rules/exits.md")   # too old: does not count
    probs, changes = docs.build(DAY)
    assert probs == []
    assert changes == [{"date": DAY.isoformat(), "doc": "docs/rules/entry.md", "added_seat": "event-analyst", "reads_30d": 3}]
    meta, _ = docs.parse(str(tmp_path / "docs" / "rules" / "entry.md"))
    assert "event-analyst" in meta["audience"]
    assert "`docs/rules/entry.md`" in docs.boot("event-analyst")
    assert "added event-analyst to `docs/rules/entry.md`" in open(tmp_path / "APPENDIX.md").read()
    assert json.loads(open(tmp_path / "ops" / "docs_changes.jsonl").readline())["added_seat"] == "event-analyst"
    assert docs.build(DAY)[1] == []   # already in the audience: no second change


def test_rotate_archives_old_entries(tmp_path):
    docs = tmp_docs(tmp_path)
    led = tmp_path / "seats" / "execution-trader" / "LEDGER.md"
    for i in range(25):
        add_entry(led, dt.date(2026, 11, 1) + dt.timedelta(days=i * 2), "none")
    assert docs.lines_of(str(led)) > docs.LIMITS["LEDGER.md"] - 20
    moved = docs.rotate()
    assert moved == [("execution-trader", 26 - docs.KEEP_ENTRIES)]
    assert len(docs.entries("execution-trader")) == docs.KEEP_ENTRIES
    arch = sorted(os.listdir(tmp_path / "seats" / "execution-trader" / "archive"))
    assert arch == ["2026-11.md", "2026-12.md"]
    assert docs.check() == []
    assert "### 2026-12-" in docs.tail("execution-trader", 1)


def test_boot_gives_tier_one():
    docs = load("docs_boot", "ops/docs.py")
    out = docs.boot("quant-researcher")
    assert out.startswith("# DUET_FIN charter") and "# Team protocol" in out and "# Quant researcher: card" in out
    assert "L10 Use raw prices" in out and "L13 " not in out and "last 3 ledger entries" in out
    assert "`docs/research/backtests.md` <-" in out and "---\nowner:" not in out


def test_one_message_round_trip(tmp_path, monkeypatch):
    """Ask, reply, follow-ups: the reply is checked, filed once, and becomes the ledger entry and session log."""
    import sys
    sys.path[:0] = [HERE, os.path.join(HERE, "ops")]
    import pytest

    from ops import talk
    docs = tmp_docs(tmp_path)
    logged = []
    monkeypatch.setattr(talk, "docs", docs)
    monkeypatch.setattr(talk, "HERE", str(tmp_path))
    monkeypatch.setattr(talk, "TALK", str(tmp_path / "talk"))
    monkeypatch.setattr(talk.metrics, "log_session", lambda *a: logged.append(a))
    with pytest.raises(ValueError, match="done_when"):
        talk.ask("risk-manager", {"goal": "x", "answer": "y"})
    tid, prompt = talk.ask("risk-manager", {"goal": "Check size", "done_when": "a number", "answer": ["verdict"]})
    text = open(prompt.split()[1].rstrip(".")).read()
    assert "# Risk manager: card" in text and "GOAL: Check size" in text and tid in text
    seen = lambda: docs.usage(talk._now().date()).get(("docs/rules/desk.md", "risk-manager"), 0)
    before = seen()
    good = {"id": tid, "status": "done", "evidence": [{"claim": "cap", "source": "docs/rules/desk.md:5"}], "assumed": [], "against": "small sample",
            "answer": {"verdict": "PASS"}, "check": "met", "confidence": 90, "files_read": ["docs/rules/desk.md"], "next_time": "same"}
    for change, why in [({"evidence": [{"claim": "a", "source": "docs/nope.md"}]}, "not found"), ({"evidence": [{"claim": "a", "source": "docs/rules/desk.md:9999"}]}, "past the end"),
                        ({"evidence": [{"claim": "a"}]}, "source"), ({"answer": {}}, "lacks 'verdict'"), ({"against": ""}, "cannot be empty"),
                        ({"confidence": 200}, "confidence"), ({"next_time": "x" * 5000}, "characters"), ({"status": "blocked"}, "needs 'ask'")]:
        with pytest.raises(ValueError, match=why):
            talk.reply({**good, **change})
    assert talk.open_tasks() and not logged                              # nothing rejected was filed
    talk.reply({**good, "status": "question", "ask": ["which sleeve?"]})
    talk.say(tid, "SPY")
    talk.reply(good)
    assert talk.open_tasks() == [] and [x[2] for x in logged] == [True, True]
    assert "Outcome: success (confidence 90" in docs.tail("risk-manager", 1) and docs.check() == []
    assert seen() == before + 2     # feeds the reading map
    with pytest.raises(ValueError, match="final reply"):
        talk.reply(good)
    talk.say(tid, "again")
    with pytest.raises(ValueError, match="fresh agent"):
        talk.say(tid, "and again")


def test_fund_report_lines():
    fr = load("fund_report_test", "ops/fund_report.py")
    rep = fr.report(dt.date(2027, 1, 21), account={"equity": "101000", "last_equity": "100500"})
    l1, l2, l3 = fr.lines(rep)
    assert l1 == "Fund $101,000: today +0.50%, since start +1.00% (T-bills +0.37%)."
    assert l2.startswith("SPY ") and "ANT " in l2 and l3.startswith("Risk: open max loss")
    assert len(fr.lines(fr.report(DAY, account={"error": "offline"}))) == 3
