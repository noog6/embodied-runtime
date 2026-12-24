"""Offline objective replay for exported single-controller validation attempts."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re

from embodied_runtime.objectives import Measurement, evaluate, number, verdict
from . import adaptive, adaptive_protocol, gait


GAIN = {"version": 1, "all": [
    {"metric": "score", "divide_by": "baseline_score", "unit": "ratio", "op": "ge", "threshold": 1.5}
]}
DIRECTION = {"version": 1, "all": [
    {"metric": "forward", "divide_by": "reference_forward", "unit": "ratio", "op": "ge", "threshold": 0.8},
    {"metric": "abs_lateral", "divide_by": "forward", "unit": "ratio", "op": "lt", "threshold": 0.1}
]}


def _identity(bundle):
    """Bind exported parameters to the same experiment key as adaptive_plan."""
    attempt = bundle["validation_attempt"]
    plan = attempt["plan"]
    source = bundle["source"]
    run = attempt["run_id"]
    match = re.fullmatch(r"RUN([1-9][0-9]*)/candidate_([1-9][0-9]?)", source)
    if (bundle["simulation_only"] is not True or not isinstance(bundle["agent"], str)
            or not bundle["agent"] or type(bundle["job"]) is not int or bundle["job"] <= 0
            or type(run) is not int or not match or int(match[1]) >= run
            or int(match[2]) > gait.MAX_CANDIDATES or plan["sources"] != [source]
            or plan["strategy"] != "validate" or plan["model"] != gait.MODEL_NAME
            or plan["engine"] != gait.ENGINE_VERSION or bundle["protocol"] != adaptive_protocol()
            or any(type(plan[k]) is not int or plan[k] != 0 for k in ("candidates", "seed"))):
        raise ValueError("incompatible validation identity")
    params = bundle["parameters"]
    vector = adaptive.parameters(params)
    digest = hashlib.sha256(json.dumps([vector]).encode()).hexdigest()
    key = f"{bundle['protocol']}:{gait.ENGINE_VERSION}:validate:0:0:{digest}"
    if (plan["parent_parameters"] != [params]
            or adaptive.parameters(plan["parent_parameters"][0]) != vector
            or plan["experiment_key"] != key):
        raise ValueError("inconsistent validation parameters")
    return dict(agent=bundle["agent"], job=bundle["job"], run=run, source=source, experiment_key=key)


def _value(value):
    if value is not None:
        number(value)
    return value


def _check_nominal(row):
    if row and row.get("friction") != gait.NOMINAL:
        raise ValueError("wrong nominal friction")
    for name in ("forward_m", "lateral_m", "score"):
        _value(row.get(name))
    if row.get("fallen") is not None and type(row["fallen"]) is not bool:
        raise ValueError("invalid fall indication")
    if all(row.get(k) is not None for k in ("forward_m", "lateral_m", "score", "fallen")):
        score = row["forward_m"] - abs(row["lateral_m"]) - int(row["fallen"])
        if not math.isclose(score, row["score"], rel_tol=1e-12, abs_tol=1e-15):
            raise ValueError("inconsistent nominal measurement")


def _validation(outcome):
    """Recheck each surface. Aggregate flags alone never establish success."""
    checks = []

    def check(name, condition, **evidence):
        status = "unknown" if condition is None else ("pass" if condition else "fail")
        checks.append(dict(name=name, status=status, **evidence))

    completed = outcome["status"] == "completed"
    check("completed", True if completed else None, recorded=outcome["status"])
    if not completed:
        return checks
    for key in ("improved", "beats_references_everywhere"):
        value = outcome.get(key)
        if value is not None and type(value) is not bool:
            raise ValueError("invalid validation flag")
        check(key, value)
    winner = outcome.get("winner")
    check("parent_selected", None if winner is None else winner == "parent", winner=winner)
    evaluation = outcome.get("evaluation", {})
    parent = outcome.get("parent_evaluation", {})
    baseline = outcome.get("baseline", {})
    for row in (evaluation, parent, baseline):
        _check_nominal(row)
    if baseline.get("fallen") is True or parent.get("fallen") is True:
        check("nominal_fall_absent", False)
    if winner == "parent" and any(
            parent.get(k) is not None and evaluation.get(k) is not None and parent[k] != evaluation[k]
            for k in ("forward_m", "lateral_m", "fallen", "score")):
        raise ValueError("conflicting parent evaluation")
    fallen = evaluation.get("fallen")
    falls = outcome.get("check_falls")
    if falls is not None and (type(falls) is not int or not 0 <= falls <= 3):
        raise ValueError("invalid fall count")
    check("no_check_falls", None if falls is None else falls == 0, count=falls)
    check("upright", None if fallen is None else not fallen)
    surfaces = outcome.get("check_friction")
    if surfaces is None:
        check("friction_checks", None)
        return checks
    if tuple(surfaces) != adaptive.CHECKS:
        raise ValueError("incompatible friction checks")
    rows = outcome.get("check_scores", {})
    for i, friction in enumerate(surfaces):
        values = {}
        for role in ("parent", "baseline", "idle"):
            row = rows.get(role, [None] * len(surfaces))
            if not isinstance(row, list) or len(row) != len(surfaces):
                raise ValueError("invalid score series")
            values[role] = _value(row[i])
        if friction == gait.NOMINAL:
            pairs = [("baseline", baseline), ("parent", parent)]
            if winner == "parent":
                pairs.append(("parent", evaluation))
            for role, row in pairs:
                if (row.get("score") is not None and values[role] is not None
                        and row["score"] != values[role]):
                    raise ValueError("conflicting nominal scores")
        for role in ("baseline", "idle"):
            candidate, reference = values["parent"], values[role]
            condition = None if None in (candidate, reference) else candidate > reference
            check(f"parent_above_{role}", condition, friction=friction,
                  candidate=candidate, reference=reference)
    return checks


def replay(bundle, objective, reference=None):
    identity = _identity(bundle)
    outcome = bundle["validation_attempt"]["outcome"]
    validation = _validation(outcome)
    # Evaluation follows the worker's winner, which may be a reference.
    selected = outcome["status"] == "completed" and outcome.get("winner") == "parent"
    row = outcome.get("evaluation", {}) if selected else {}
    baseline = outcome.get("baseline", {}) if row else {}
    prefix = f"RUN{identity['run']}.outcome."
    lateral = _value(row.get("lateral_m"))
    measurements = {
        "forward": Measurement("m", _value(row.get("forward_m")), prefix + "evaluation.forward_m"),
        "abs_lateral": Measurement("m", None if lateral is None else abs(lateral), prefix + "evaluation.lateral_m"),
        "score": Measurement("m", _value(row.get("score")), prefix + "evaluation.score"),
        "baseline_score": Measurement("m", _value(baseline.get("score")), prefix + "baseline.score"),
        "reference_forward": Measurement("m", None, "no reference"),
    }
    pin = None
    if reference is not None:
        pin = _identity(reference)
        if (pin["agent"] != identity["agent"] or pin["job"] != identity["job"]
                or pin["run"] > identity["run"]
                or (pin["run"] == identity["run"] and reference != bundle)):
            raise ValueError("incompatible reference")
        previous = reference["validation_attempt"]["outcome"]
        if verdict(_validation(previous)) != "pass":
            raise ValueError("reference requires a successful validation")
        measurements["reference_forward"] = Measurement(
            "m", _value(previous["evaluation"].get("forward_m")), f"RUN{pin['run']}.outcome.evaluation.forward_m")
    result = evaluate(objective, measurements)
    return dict(identity=identity, reference=pin, objective=result, validation=validation,
                status=verdict(validation + result["checks"]))


def _read(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON field")
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--objective", type=Path)
    args = parser.parse_args()
    try:
        bundle = _read(args.archive)
        reference = _read(args.reference) if args.reference else None
        if args.objective:
            result = replay(bundle, _read(args.objective), reference)
        else:
            result = dict(gain=replay(bundle, GAIN), directional=replay(bundle, DIRECTION, reference))
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError) as error:
        parser.error(f"invalid replay input: {error}")


if __name__ == "__main__":
    main()
