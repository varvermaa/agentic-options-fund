#!/usr/bin/env python3
"""The private learnings in records/ as one packed file for the private AWS store.

python3 ops/learnings.py pack <file>                 write the packed file
python3 ops/learnings.py unpack <file> [--replace]   restore it; a newer file here is kept unless told to replace it
python3 ops/learnings.py stored                      remember that the learnings as they are now have been stored
"""
import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
FOLDER = "records"
PACKED_NAME = "learnings.tar.gz"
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


def pack(target: Path, root: Path = ROOT) -> int:
    found = files(root)
    if not found:
        raise ValueError("there are no learnings to pack")
    draft = target.with_name(f"{target.name}.tmp")
    with tarfile.open(draft, "w:gz") as archive:
        for path in found:
            archive.add(path, arcname=path.relative_to(root).as_posix())
    os.replace(draft, target)
    return len(found)


def allowed(member: tarfile.TarInfo) -> bool:
    parts = PurePosixPath(member.name).parts
    inside = bool(parts) and parts[0] == FOLDER and ".." not in parts
    return inside and (member.isdir() or member.isfile() and len(parts) > 1)


def unpack(source: Path, root: Path = ROOT, replace: bool = False) -> list[str]:
    """Reads and checks every member before writing any; returns the newer files here that were kept."""
    with tarfile.open(source) as archive:
        members = archive.getmembers()
        refused = next((m.name for m in members if not allowed(m)), None)
        if refused is not None:
            raise ValueError(f"refused: {refused!r} is not a plain file under {FOLDER}/")
        found = [(m, reader.read()) for m in members if m.isfile() and (reader := archive.extractfile(m))]
    kept = []
    for member, content in found:
        target = root / member.name
        if target.exists() and target.read_bytes() == content:
            continue
        if target.exists() and not replace and target.stat().st_mtime > member.mtime:
            kept.append(member.name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        draft = target.with_name(f"{target.name}.tmp")
        draft.write_bytes(content)
        os.utime(draft, (member.mtime, member.mtime))
        os.replace(draft, target)
    return kept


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
    return "the learnings have changed since they were last stored: pack them, put the file in the private store, then run ops/learnings.py stored"


def main(arguments: list[str]) -> None:
    match arguments:
        case ["pack", target]:
            print(f"packed {pack(Path(target))} files")
        case ["unpack", source, *flags] if flags in ([], ["--replace"]):
            kept = unpack(Path(source), replace=bool(flags))
            print(f"unpacked; newer files here were kept: {', '.join(kept)}" if kept else "unpacked")
        case ["stored"]:
            remember({"stored": fingerprint()}, ROOT)
            print("remembered as stored")
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, EOFError, tarfile.TarError) as problem:
        sys.exit(f"learnings: {problem}".splitlines()[0])
