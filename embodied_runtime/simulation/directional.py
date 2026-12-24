"""Directional campaign criteria over existing measured adaptive trials."""

from decimal import Decimal
import math
import re

from . import _resolve_source, adaptive, adaptive_protocol, gait


def _distance(value):
    return type(value) in (int, float) and math.isfinite(value)


def validated(plan, outcome):
    """Require all three comparisons for the same upright controller."""
    scores = outcome.get("check_scores", {})
    if not (plan.get("strategy") == "validate" and outcome.get("status") == "completed"
            and outcome.get("winner") == "parent" and outcome.get("improved") is True
            and outcome.get("beats_references_everywhere") is True
            and tuple(outcome.get("check_friction", ())) == adaptive.CHECKS):
        return False
    rows = [scores.get(role, []) for role in ("parent", "baseline", "idle")]
    return (all(len(row) == 3 and all(map(_distance, row)) for row in rows)
            and all(candidate > max(saved, idle) for candidate, saved, idle in zip(*rows)))


def reference(store, job_id, run_id):
    """Pin a successful same-Job validation to its original training candidate."""
    history = store.simulation_history(job_id, run_id=run_id)
    if not history:
        raise ValueError("Missing validation for this Job")
    plan, outcome = history[0]["plan"], history[0]["outcome"]
    evaluation = outcome.get("evaluation") or {}
    forward = evaluation.get("forward_m")
    if not (validated(plan, outcome) and plan.get("model") == gait.MODEL_NAME
            and plan.get("engine") == gait.ENGINE_VERSION
            and plan.get("experiment_key", "").split(":")[0] == adaptive_protocol()
            and evaluation.get("fallen") is False and evaluation.get("friction") == gait.NOMINAL
            and _distance(forward) and forward > 0 and len(plan.get("sources", [])) == 1):
        raise ValueError("Expected a compatible winning validation Run")
    source = plan["sources"][0]
    if (not isinstance(source, str) or source == "baseline"
            or [_resolve_source(store, job_id, run_id, source)] != plan.get("parent_parameters")):
        raise ValueError("Validation source mismatch")
    return dict(validation_run=run_id, source=source, reference_forward_m=forward,
                minimum_forward_m=float(Decimal(str(forward)) * Decimal("0.8")),
                max_drift_fraction_exclusive=0.1)


def objective(target):
    return (f"Simulation only. Refine {target['source']} from RUN{target['validation_run']} "
            "or upright children of this campaign. Only refine and validate are allowed. "
            "Use fresh refinement seeds. Inspect children and validate promising ones individually. "
            f"At 0.95 retain at least 80% forward travel ({target['minimum_forward_m']} m) "
            "with absolute lateral drift strictly below 10% of forward travel. "
            "Require an upright validation beating baseline and idle scores at 0.70, 0.95 and 1.20. "
            "One experiment per slot. Report measurements and next step. No deployment.")


def check_plan(record, plan):
    """Only allow the pinned root or children of refinements in this campaign."""
    if not record or "directional" not in record:
        return
    target = record["directional"]
    sources = plan.get("sources", [])
    if plan.get("strategy") in ("refine", "validate") and len(sources) == 1:
        if plan["strategy"] == "refine" and sources[0] == target["source"]:
            return
        match = re.fullmatch(r"RUN([1-9][0-9]*)/candidate_[1-9][0-9]*", sources[0])
        if match and any(s.get("run") == int(match[1]) and s["status"] == "closed"
                         for s in record["slots"].values()):
            # adaptive_plan already resolved this candidate against completed
            # same-Job training rows. Validations cannot produce children.
            return
    raise ValueError("Refine the directional source or refine/validate a campaign child")


def nominal_pass(target, evaluation):
    forward, lateral = evaluation.get("forward_m"), evaluation.get("lateral_m")
    return (evaluation.get("fallen") is False and evaluation.get("friction") == gait.NOMINAL
            and _distance(forward) and _distance(lateral)
            and forward >= target["minimum_forward_m"]
            and abs(Decimal(str(lateral))) < Decimal(str(forward)) * Decimal("0.1"))
