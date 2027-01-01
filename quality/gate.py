#!/usr/bin/env python3
"""The one check every change must pass: contract, lint, types, code policy, secrets, tests.

python3 fund.py gate          everything (the commit hook)
python3 fund.py gate fast     without the tests (runs after each edit)
python3 fund.py gate coder    everything, and fails if the change touches the tests or the contract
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
from config.firm import LIMITS_ONLY_THE_CLIENT_CHANGES, RULES, changed_client_limits, file_of_rule, owner_of
from contracts import generate_contract
from memory import brain, brief
from memory.standard import record_problems
from trading import checks

MIN_CODE_SHARE = 0.95
DATA_FOLDERS = ("brain", "records")
LAYERS = (("contracts", "config"), ("storage",), ("trading",), ("reporting",), ("memory",), ("agents",), ("quality",), ("cloud",))
CODE_SUFFIXES, PROSE_SUFFIXES = {".py", ".sh", ".graphql", ".toml"}, {".md", ".txt", ".jsonl"}
ALLOWED_COMMENTS = re.compile(r"#(!|\s*(noqa|type: ignore))")
WRITTEN_BY_THE_SUPERVISOR = ("tests/", "contracts/schema.graphql", "contracts/contract.py", "config/firm.py")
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


def imports(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, module) of every absolute import anywhere in the file."""
    nodes = list(ast.walk(tree))
    found = [(node.lineno, alias.name) for node in nodes if isinstance(node, ast.Import) for alias in node.names]
    return found + [(node.lineno, node.module) for node in nodes if isinstance(node, ast.ImportFrom) and node.module and not node.level]


def layer_problems() -> Problems:
    """Every import, also inside a function, that reaches a layer to the right of its own."""
    level = {package: number for number, packages in enumerate(LAYERS) for package in packages}
    return [f"{name(path)}:{line} imports {module}: {own} may not import {module.split('.')[0]}"
            for own in level for path in sorted((ROOT / own).rglob("*.py"))
            for line, module in imports(ast.parse(path.read_text())) if level.get(module.split(".")[0], 0) > level[own]]


def unowned_code() -> Problems:
    return [f"{name(p)} has no owner in config/firm.py" for p in tracked(".py") if owner_of(name(p)) is None]


def generated_files() -> Problems:
    stale_contract = generate_contract.stale()
    setup = subprocess.run([sys.executable, "cloud/aws_setup.py", "check"], cwd=ROOT, capture_output=True, text=True)
    stale_setup = [] if setup.returncode == 0 else [(setup.stdout + setup.stderr).strip()[-3000:]]
    return stale_contract + stale_setup + [f"{f} is stale: python3 fund.py brief agents" for f in brief.stale_agent_files()]


def client_limits() -> Problems:
    settings = json.loads((ROOT / "config/desk.json").read_text())
    return [f"config/desk.json changes {k}; the client agreed {LIMITS_ONLY_THE_CLIENT_CHANGES[k]}" for k in changed_client_limits(settings)]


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
                                      prose_budget, dead_pointers, layer_problems, unowned_code, client_limits, secrets, private_learnings, brain.lesson_problems,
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
