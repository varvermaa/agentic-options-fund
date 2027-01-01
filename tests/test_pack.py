"""The nightly backup must hold every text file of the fund, whatever else is in the repo."""

import json
from pathlib import Path

from quality import pack


def test_the_backup_works_with_a_binary_file_in_the_repo(tmp_path: Path) -> None:
    out = tmp_path / "bundle.json"
    pack.pack(str(out))
    saved = {f["path"] for f in json.loads(out.read_text())["meta"]}
    tracked = {str(p.relative_to(pack.ROOT)) for p in pack.tracked_files()}
    assert tracked - saved == {"cloud/zoneinfo/America/New_York", "docs/how-it-works.png"}
