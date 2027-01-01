"""Pick the coding agent from what a change can break: `python3 fund.py blast_radius <file>...`."""

import ast
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
ORDER_FUNCTIONS = {"submit_mleg", "replace_order", "cancel_order", "submit_stock", "submit_order", "execute"}
WIDELY_IMPORTED = 5


class Assignment(NamedTuple):
    file: str
    radius: str
    model: str
    effort: str
    dependents: int


def modules() -> dict[str, Path]:
    folders = [ROOT, *(ROOT / name for name in ("agents", "cloud", "config", "contracts", "memory", "quality", "reporting", "trading"))]
    return {p.stem: p for folder in folders for p in folder.glob("*.py") if p.stem != "__init__"}


def imported_names(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {alias.name.rsplit(".", 1)[-1] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {alias.name for alias in node.names} | {(node.module or "").rsplit(".", 1)[-1]}
    return names


def dependents(name: str, imports: dict[str, set[str]]) -> set[str]:
    reached, queue = set[str](), [name]
    while queue:
        current = queue.pop()
        new = {m for m, used in imports.items() if current in used} - reached - {name}
        reached |= new
        queue += new
    return reached


def can_send_orders(path: Path) -> bool:
    calls = [n.func for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Call)]
    called = {f.attr if isinstance(f, ast.Attribute) else f.id for f in calls if isinstance(f, ast.Attribute | ast.Name)}
    return bool(called & ORDER_FUNCTIONS)


def assign(name: str) -> Assignment:
    known = modules()
    imports = {m: imported_names(p) for m, p in known.items()}
    users = dependents(name, imports)
    is_high = len(users) >= WIDELY_IMPORTED or can_send_orders(known[name])
    model, effort = ("sonnet", "high") if is_high else ("haiku", "low")
    return Assignment(str(known[name].relative_to(ROOT)), "high" if is_high else "low", model, effort, len(users))


if __name__ == "__main__":
    for target in sys.argv[1:] or sorted(modules()):
        print(*assign(Path(target).stem))
