#!/usr/bin/env python3
"""The one check every change must pass: contract, lint, types, code policy, secrets, tests.

python3 ops/gate.py          everything (the commit hook)
python3 ops/gate.py fast     without the tests (runs after each edit)
python3 ops/gate.py coder    everything, and fails if the change touches the tests or the contract
"""

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from antpaper.firm import LIMITS_ONLY_THE_CLIENT_CHANGES, RULES, changed_client_limits, file_of_rule, owner_of
from ops import aws_setup, brain, brief, checks, generate_contract
from ops.standard import record_problems

MIN_CODE_SHARE = 0.95
DATA_FOLDERS = ("brain", "records")
CODE_SUFFIXES, PROSE_SUFFIXES = {".py", ".sh", ".graphql", ".toml"}, {".md", ".txt", ".jsonl"}
ALLOWED_COMMENTS = re.compile(r"#(!|\s*(noqa|type: ignore))")
WRITTEN_BY_THE_SUPERVISOR = ("tests/", "schema.graphql", "antpaper/contract.py", "antpaper/firm.py")
type Problems = list[str]


def tracked(*suffixes: str) -> list[Path]:
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return [ROOT / f for f in listed if (ROOT / f).is_file() and (not suffixes or Path(f).suffix in suffixes)]


def name(path: Path) -> str:
    return str(path.relative_to(ROOT))


def tool(*command: str) -> Problems:
    done = subprocess.run([sys.executable, "-m", *command], cwd=ROOT, capture_output=True, text=True)
    return [] if done.returncode == 0 else [(done.stdout + done.stderr).strip()[-3000:]]


def comments() -> Problems:
    found = []
    for path in tracked(".py"):
        for token in tokenize.generate_tokens(io.StringIO(path.read_text()).readline):
            if token.type == tokenize.COMMENT and not ALLOWED_COMMENTS.match(token.string):
                found.append(f"{name(path)}:{token.start[0]} comment: say it with a name, a type or a test")
    return found


def long_docstrings() -> Problems:
    found = []
    for path in tracked(".py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.FunctionDef | ast.ClassDef) and "\n" in (ast.get_docstring(node) or ""):
                found.append(f"{name(path)}:{node.lineno} docstring of {node.name} is over one line")
    return found


def code_share() -> float:
    def size(suffixes: set[str]) -> int:
        return sum(len(p.read_text(errors="ignore")) for p in tracked(*suffixes) if p.relative_to(ROOT).parts[0] not in DATA_FOLDERS)
    code = size(CODE_SUFFIXES)
    return code / (code + size(PROSE_SUFFIXES))


def prose_budget() -> Problems:
    share = code_share()
    return [] if share >= MIN_CODE_SHARE else [f"code is {share:.1%} of code plus prose; the floor is {MIN_CODE_SHARE:.0%}"]


def dead_pointers() -> Problems:
    found = [f"rule {rule} points to a missing function {place}" for rule, place in RULES.items()
             if not re.search(rf"^def {place.split(':')[1]}\(", (ROOT / file_of_rule(rule)).read_text(), re.M)]
    for path in tracked(".md", ".sh"):
        mentioned = re.findall(r"[\w.-]+/[\w./-]*\.(?:py|md|json|graphql|sh)\b", path.read_text().replace("$HOME/agentic-options-fund/", ""))
        found += [f"{name(path)} points to missing {file}" for file in mentioned if not file.startswith(("state/", "brain/", "records/"))
                  and not (ROOT / file).exists()]
    return found


def unowned_code() -> Problems:
    return [f"{name(p)} has no owner in antpaper/firm.py" for p in tracked(".py") if owner_of(name(p)) is None]


def generated_files() -> Problems:
    stale_contract = generate_contract.stale()
    stale_setup = [] if aws_setup.current() else ["aws/exit-watch.json is stale: python3 ops/aws_setup.py"]
    return stale_contract + stale_setup + [f"{f} is stale: python3 ops/brief.py agents" for f in brief.stale_agent_files()]


def client_limits() -> Problems:
    return [f"desk.json changes {k}; the client agreed {LIMITS_ONLY_THE_CLIENT_CHANGES[k]}" for k in changed_client_limits(json.loads((ROOT / "desk.json").read_text()))]


def secrets() -> Problems:
    clean, text = checks.secrets()
    return [] if clean else [text]


def private_learnings(paths: list[str] | None = None) -> Problems:
    """The learnings never enter the public repository; without paths, every file git tracks or has staged is checked."""
    if paths is None:
        paths = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return [f"{path} is a private learning: it must not be committed" for path in paths
            if path.startswith(("records/", "brain/")) or path == "ops/experiments.json" or Path(path).name == "learnings.tar.gz"]


def supervisor_files_untouched() -> Problems:
    changed = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return [f"{line[3:]} belongs to the supervisor" for line in changed if line[3:].startswith(WRITTEN_BY_THE_SUPERVISOR)]


FAST: list[Callable[[], Problems]] = [generated_files, lambda: tool("ruff", "check", "--output-format=concise", "."), lambda: tool("mypy", "."), comments, long_docstrings,
                                      prose_budget, dead_pointers, unowned_code, client_limits, secrets, private_learnings, brain.lesson_problems,
                                      record_problems]


def problems(mode: str) -> Problems:
    found = [p for check in FAST for p in check()]
    if mode == "coder":
        found += supervisor_files_untouched()
    return found if found or mode == "fast" else tool("pytest", "-q", "-n", "auto", "tests")


if __name__ == "__main__":
    failures = problems(sys.argv[1] if len(sys.argv) > 1 else "full")
    print("\n".join(failures) or f"gate passed; code is {code_share():.1%} of code plus prose")
    sys.exit(bool(failures))
