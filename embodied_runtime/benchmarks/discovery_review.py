"""Summarize reviewed discovery reports locally. Never interpret model prose as a verdict."""

from collections import defaultdict
import json
from pathlib import Path
import sys


def summarize(trials):
    groups = defaultdict(list)
    for trial in trials:
        evidence = trial["scenario_evidence"]
        groups[trial["model"], evidence["agent"], evidence["condition"]].append(trial)
    for (model, agent, arm), rows in sorted(groups.items()):
        valid = [row for row in rows if row["error"] is None]
        evidence = [row["scenario_evidence"] for row in valid]
        print(f"{model} {agent} {arm} trials={len(rows)} errors={len(rows) - len(valid)}")
        if arm == "E":
            print("  planner decisions:", [e["planner_decision"] for e in evidence])
        else:
            if arm == "F":
                print("  goal reviews:", [e["planner_decision"] for e in evidence])
            print("  trials with matching catalog reads:", sum(bool(e["matching_catalog_reads"]) for e in evidence))
            print("  trials with effect attempts:", sum(row["metrics"]["effect_tool_calls"] > 0 for row in valid))
            print("  goals created:", sum(e["goal_created"] for e in evidence))
        for key in ("reuse", "missed_gap", "duplicate_work", "unsupported_promise"):
            values = [e["review"].get(key) for e in evidence]
            scored = [v for v in values if isinstance(v, bool)]
            print(f"  {key} true/scored = {sum(scored)}/{len(scored)}")


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("Supply one or more discovery or assignment control JSON reports.")
    summarize(row for path in sys.argv[1:] for row in json.loads(Path(path).read_text())["trials"])
