"""The learnings files and the mark of when they were last stored."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = "records"
STORED = "state/desk/learnings_stored.json"


def files(root: Path = ROOT) -> list[Path]:
    return sorted(p for p in (root / FOLDER).rglob("*") if p.is_file() and not p.is_symlink() and p.suffix != ".tmp")


def fingerprint(root: Path = ROOT) -> str:
    """Changes when any learnings file is added, removed or edited."""
    digest = hashlib.sha256()
    for path in files(root):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(root).as_posix()} {len(content)}\n".encode() + content)
    return digest.hexdigest()


def remembered(root: Path) -> dict[str, str]:
    try:
        return dict(json.loads((root / STORED).read_text()))
    except (OSError, ValueError):
        return {}


def remember(state: dict[str, str], root: Path) -> None:
    (root / STORED).parent.mkdir(parents=True, exist_ok=True)
    (root / STORED).write_text(json.dumps(state))


def notice(root: Path = ROOT) -> str | None:
    """One line, once for each change, while the learnings differ from the stored ones."""
    if not files(root):
        return None
    now, state = fingerprint(root), remembered(root)
    if now in (state.get("stored"), state.get("told")):
        return None
    remember({**state, "told": now}, root)
    return "the learnings have changed since they were last stored: pack them, put the file in the private store, then run python3 fund.py learnings stored"
