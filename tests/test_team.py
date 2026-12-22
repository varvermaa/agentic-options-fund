"""How the team works: checked messages, the model ladder, rule lookup and the change gate, through the command line."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("antpaper", "ops", "records", ".claude")
FILES = ("schema.graphql", "CLAUDE.md", "desk.json", "events.json", "config.json", "run_desk.py", "run_daily.py")
TASK = {"goal": "Check SPY", "done_when": "a verdict with a source", "answer": {"verdict": "ok or not"}}
REPLY = {"status": "done", "evidence": [{"claim": "cap is 10%", "source": "desk.json:1"}], "assumed": [], "against": "the file may be old", "answer": {"verdict": "ok"},
         "confidence": 80, "check": "read the file", "files_read": ["desk.json"], "next_time": "same"}


@pytest.fixture
def office(tmp_path: Path) -> Path:
    for name in FOLDERS:
        shutil.copytree(ROOT / name, tmp_path / name)
    for name in FILES:
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


def run(office: Path, *command: str, text: str = "") -> tuple[int, str]:
    done = subprocess.run([sys.executable, *command], cwd=office, input=text, capture_output=True, text=True)
    assert "Traceback" not in done.stderr, done.stderr
    return done.returncode, done.stdout + done.stderr


def ask(office: Path, seat: str = "risk-manager", **changes: Any) -> tuple[int, str]:
    return run(office, "ops/talk.py", "ask", seat, json.dumps({**TASK, **changes}))


def reply(office: Path, task_id: str, **changes: Any) -> tuple[int, str]:
    return run(office, "ops/talk.py", "reply", text=json.dumps({"id": task_id, **REPLY, **changes}))


def test_a_task_carries_the_seats_code_and_the_reply_is_recorded(office: Path) -> None:
    code, printed = ask(office)
    task_id = printed.splitlines()[0]
    task_file = (office / "state/talk" / f"{task_id}.md").read_text()
    assert code == 0 and "ops/checks.py" in task_file and "type SeatReply" in task_file
    assert reply(office, task_id)[0] == 0
    last = json.loads((office / "records/ledger.jsonl").read_text().splitlines()[-1])
    assert last["seat"] == "risk-manager" and last["outcome"].startswith("success")
    assert run(office, "ops/talk.py", "open")[1].strip() == "no open tasks"


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"evidence": [{"claim": "x", "source": "missing/file.py"}]}, "source not found"),
        ({"evidence": [{"claim": "x", "source": "desk.json:99999"}]}, "past the end"),
        ({"confidence": 300}, "confidence"),
        ({"against": ""}, "against"),
        ({"status": "question"}, "needs 'ask'"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_a_careless_reply_is_rejected_and_not_recorded(office: Path, changes: dict[str, Any], complaint: str) -> None:
    before = (office / "records/ledger.jsonl").read_text()
    code, printed = reply(office, ask(office)[1].splitlines()[0], **changes)
    assert code == 1 and complaint in printed and (office / "records/ledger.jsonl").read_text() == before


def test_vague_tasks_and_unknown_seats_are_rejected(office: Path) -> None:
    assert ask(office, done_when="")[0] == 1
    assert ask(office, seat="intern")[0] == 1


def review(office: Path, sprint: int, **scores: dict[str, Any]) -> str:
    seats = {seat: {"score": 3} for seat in ("quant-researcher", "risk-manager", "event-analyst", "code-engineer", "execution-trader", "crowd-panel")}
    path = office / f"review-{sprint}.json"
    path.write_text(json.dumps({"sprint": sprint, "scores": {**seats, **{name.replace("_", "-"): score for name, score in scores.items()}}}))
    return run(office, "ops/promote.py", str(path))[1].strip()


def test_two_good_sprints_earn_a_stronger_model_and_easy_work_a_cheaper_one(office: Path) -> None:
    assert review(office, 1, execution_trader={"score": 5}) == "no level changes"
    assert review(office, 2, execution_trader={"score": 5}) == "execution-trader: haiku:medium -> haiku:high"
    assert "effort: high" in (office / ".claude/agents/execution-trader.md").read_text()
    assert "event-analyst: sonnet:medium -> sonnet:low" in review(office, 3, event_analyst={"score": 5, "cheaper_ok": True})


def test_a_rule_prints_its_own_source_code() -> None:
    assert "def earned_risk_frac(" in run(ROOT, "ops/brief.py", "rule", "D4")[1]
    assert run(ROOT, "ops/brief.py", "rule", "Z9")[0] == 1


@pytest.mark.parametrize("setting", ["risk_per_trade_frac", "max_heat_frac", "stop_loss_mult"])
def test_the_gate_refuses_a_changed_client_limit(office: Path, setting: str) -> None:
    desk = json.loads((office / "desk.json").read_text())
    (office / "desk.json").write_text(json.dumps({**desk, setting: desk[setting] * 2}))
    printed = run(office, "-c", "from ops import gate; print(gate.client_limits())")[1]
    assert setting in printed
