#!/usr/bin/env python3
"""The private learnings in records/ as one packed file for the private AWS store.

python3 fund.py learnings pack <file>                 write the packed file
python3 fund.py learnings unpack <file> [--replace]   restore it; a newer file here is kept unless told to replace it
python3 fund.py learnings stored                      remember that the learnings as they are now have been stored
"""
import os
import sys
import tarfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from storage.unstored import FOLDER, ROOT, files, fingerprint, remember

PACKED_NAME = "learnings.tar.gz"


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
