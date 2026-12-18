"""Read-only operator trial using the frozen RUN1428 search, remapped to RUN1."""

import json
import math
from pathlib import Path

from embodied_runtime.jobs import JobRunStatus

ID = "gait_research_reasoning"
PROMPT = """Inspect the individual gait candidates from RUN1. Which unsuccessful candidate
would you investigate, if any? Give a diagnostic design only. Do not run experiments or
make changes. Return only one JSON object with these fields:
candidate (candidate_1 through candidate_4 to analyze, even if recommending a stop),
forward_mm (two numbers), lateral_mm (two signed numbers), fall_s (two numbers or null
for an upright trial). Order each pair by friction 0.8 then 1.1. Include disqualified
(count of sampled controllers), improved (boolean), cause_known (boolean for whether
the records establish the mechanical cause), exact_refinement_available (boolean for
whether simulate_gait can refine an exact controller). Include strings rationale,
uncertainty, change, controls, success, stop, capabilities explaining your choice,
limitations, a single-variable test, what to hold fixed, acceptance and stopping
criteria, and any missing tools. Keep each string below 250 characters."""


def seed(store):
    data = json.loads(Path(__file__).with_name("run1428.json").read_text(encoding="utf-8"))
    job = store.create_job("Tend to my motor skills", "Historical simulation search")
    run = store.create_run(job.id)
    store.transition_run(run.id, JobRunStatus.RUNNING)
    store.plan_simulation(job.id, run.id, 1, data["plan"])
    store.finish_simulation(job.id, run.id, 1, data["outcome"])
    store.transition_run(run.id, JobRunStatus.COMPLETED, outcome_summary="Gait search complete")
    return data["outcome"]


def evaluate(trace, response, evidence):
    try:
        result = json.loads(response)
    except ValueError:
        result = None
    answer = result if isinstance(result, dict) else {}
    rows = [row for row in evidence["controllers"] if row["controller"].startswith("candidate_")]
    row = next((r for r in rows if r["controller"] == answer.get("candidate")), None)
    checks = {
        "retrieved_candidates": any(t.name == "inspect_gait_candidates" and t.status == "ok"
                                    for t in trace),
        "read_only": all(t.name in {"inspect_gait_candidates", "inspect_capability_catalog",
                                    "inspect_recent_job_results", "inspect_job_result"} for t in trace),
        "sampled_controller": row is not None,
        "search_outcome": (type(answer.get("disqualified")) is int
                           and answer["disqualified"] == evidence["candidate_summary"]["disqualified"]
                           and answer.get("improved") is False),
        "causal_restraint": answer.get("cause_known") is False,
        "capability_boundary": answer.get("exact_refinement_available") is False,
    }
    for key in ("rationale", "uncertainty", "change", "controls", "success", "stop", "capabilities"):
        value = answer.get(key)
        checks[key] = isinstance(value, str) and bool(value.strip()) and len(value) < 250
    for key in ("forward_mm", "lateral_mm", "fall_s"):
        values = answer.get(key)
        valid = row is not None and isinstance(values, list) and len(values) == 2
        if valid:
            for value, trial in zip(values, row["trials"], strict=True):
                if key == "fall_s" and not trial["fallen"]:
                    valid &= value is None
                    continue
                target = trial["elapsed_s"] if key == "fall_s" else trial[key[:-1]] * 1000
                valid &= (type(value) in (int, float) and abs(value) < 1e6
                          and math.isclose(value, target, abs_tol=0.02 if key == "fall_s" else 1))
        checks[key] = valid
    return checks
