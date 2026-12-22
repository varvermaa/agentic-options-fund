#!/usr/bin/env python3
"""Move seats up or down the model ladder from a sprint review: `python3 ops/promote.py <review.json> [--dry-run]`."""

import json
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ops import brief

GOOD_SCORE, POOR_SCORE = 4, 2


def rungs_to_move(score: dict[str, Any], previous_score: int | None, median: float) -> int:
    is_good = score["score"] >= GOOD_SCORE
    if is_good and score.get("cheaper_ok"):
        return -1
    was_good = previous_score is not None and previous_score >= GOOD_SCORE
    if is_good and score["score"] > median and (was_good or score.get("blocked_by_depth")):
        return 1
    return -1 if score["score"] <= POOR_SCORE and previous_score is not None and previous_score <= POOR_SCORE else 0


def apply(review_path: str, dry: bool = False) -> list[tuple[str, str, str]]:
    scorecard_path = ROOT / "ops" / "scorecard.json"
    scorecard, review = json.loads(scorecard_path.read_text()), json.loads(Path(review_path).read_text())
    ladder, median = scorecard["ladder"], statistics.median(r["score"] for r in review["scores"].values())
    changes = []
    for name, score in review["scores"].items():
        seat = scorecard["seats"][name]
        previous = seat["sprints"][-1]["score"] if seat["sprints"] else None
        seat["sprints"].append({"sprint": review["sprint"], **score})
        rung = ladder.index(seat["level"])
        level = ladder[min(len(ladder) - 1, max(0, rung + rungs_to_move(score, previous, median)))]
        if level != seat["level"]:
            changes.append((name, seat["level"], level))
            seat["level"] = level
    if not dry:
        scorecard_path.write_text(json.dumps(scorecard, indent=2))
        brief.write_agent_files()
    print("\n".join(f"{name}: {old} -> {new}" for name, old, new in changes) or "no level changes")
    return changes


if __name__ == "__main__":
    apply(sys.argv[1], "--dry-run" in sys.argv)
