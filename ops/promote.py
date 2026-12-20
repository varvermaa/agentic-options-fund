#!/usr/bin/env python3
"""DUET_FIN capability ladder: apply the sprint review's scores to each seat's model and reasoning effort.

Not a reward for the model (models have no motives): an allocation rule. A seat that delivered more
value than its peers gets more capability where it may pay off; a seat whose work a cheaper setting
handles well moves down. Deterministic:
- score each seat 1-5 at sprint review (portfolio manager, evidence in the seat's ledger);
- promote one rung: score >= 4 AND above the median of this sprint's scores AND (2 sprints in a row >= 4
  or the seat's top task was blocked by depth, noted as "blocked_by_depth");
- demote one rung: score <= 2 two sprints in a row, or score >= 4 with "cheaper_ok" (the work was easy);
- never above opus:max (Fable only with the owner's approval), never below haiku:low.
Writes the new level into .claude/agents/<seat>.md frontmatter (model, effort) and ops/scorecard.json.
  python3 ops/promote.py sprints/sprint-01-review.json
"""
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def apply(review_path, dry=False):
    sc_path = os.path.join(HERE, "ops", "scorecard.json")
    sc = json.load(open(sc_path))
    review = json.load(open(review_path))
    ladder = sc["ladder"]
    med = statistics.median(r["score"] for r in review["scores"].values())
    changes = []
    for seat, r in review["scores"].items():
        s = sc["seats"][seat]
        s["sprints"].append({"sprint": review["sprint"], **r})
        i = ladder.index(s["level"])
        prev = s["sprints"][-2]["score"] if len(s["sprints"]) >= 2 else None
        new = i
        if r["score"] >= 4 and r.get("cheaper_ok"):
            new = max(0, i - 1)
        elif r["score"] >= 4 and r["score"] > med and ((prev or 0) >= 4 or r.get("blocked_by_depth")):
            new = min(len(ladder) - 1, i + 1)
        elif r["score"] <= 2 and prev is not None and prev <= 2:
            new = max(0, i - 1)
        if new != i:
            changes.append((seat, s["level"], ladder[new]))
            s["level"] = ladder[new]
    if not dry:
        json.dump(sc, open(sc_path, "w"), indent=2)
        for seat, s in sc["seats"].items():
            p = os.path.join(HERE, ".claude", "agents", f"{seat}.md")
            model, effort = s["level"].split(":")
            t = open(p).read()
            t = re.sub(r"^model: .*$", f"model: {model}", t, count=1, flags=re.M)
            t = re.sub(r"^effort: .*\n", "", t, count=1, flags=re.M)
            t = t.replace(f"model: {model}\n", f"model: {model}\neffort: {effort}\n", 1)
            open(p, "w").write(t)
    for c in changes:
        print(f"{c[0]}: {c[1]} -> {c[2]}")
    if not changes:
        print("no level changes")
    return changes


if __name__ == "__main__":
    apply(sys.argv[1], "--dry-run" in sys.argv)
