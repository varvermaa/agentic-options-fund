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
    for f in ("AGENT.md", "ops/scorecard.json"):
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
    role = open(tmp_path / "seats" / "risk-manager" / "ROLE.md").read()
    assert "`docs/rules/exits.md`" in role and "`docs/rules/learning.md`" not in role   # map follows audiences
    assert "`docs/fund/charter.md`:" not in role                                         # boot docs not repeated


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
    assert "`docs/rules/entry.md`" in open(tmp_path / "seats" / "event-analyst" / "ROLE.md").read()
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
    assert out.startswith("# Quant researcher: role card")
    assert "last 3 ledger entries" in out and "# DUET_FIN charter" in out and "---\nid:" not in out


def test_fund_report_lines():
    fr = load("fund_report_test", "ops/fund_report.py")
    rep = fr.report(dt.date(2027, 1, 21), account={"equity": "101000", "last_equity": "100500"})
    l1, l2, l3 = fr.lines(rep)
    assert l1 == "Fund $101,000: today +0.50%, since start +1.00% (T-bills +0.37%)."
    assert l2.startswith("SPY ") and "ANT " in l2 and l3.startswith("Risk: open max loss")
    assert len(fr.lines(fr.report(DAY, account={"error": "offline"}))) == 3
