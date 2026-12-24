"""Offline review of a retained validation. No dispatch or approval path."""

import argparse
import json
from pathlib import Path

from embodied_runtime.investigations import digest, preserve, review_record
from . import adaptive
from .replay import DIRECTION, GAIN, _read, replay


# A request for one local search and one independent validation. Never a grant.
REQUEST = dict(experiments=2, candidates=adaptive.MAX_LOCAL, cpu_s=120,
               wall_s=180, cognition_micro_usd=250_000)


def _bound_request(request):
    if not isinstance(request, dict) or request.keys() != REQUEST.keys():
        raise ValueError("expected a complete resource request")
    for key, ceiling in REQUEST.items():
        value = request[key]
        if type(value) is not int or not 1 <= value <= ceiling:
            raise ValueError(f"invalid request for {key}")
    if request["experiments"] != 2:
        raise ValueError("refinement requires a separate validation slot")
    return request.copy()


def _recommend(gain, assessment):
    if assessment is None:
        if gain["status"] == "unknown":
            return dict(decision="escalate", rationale="The validation is inconclusive. Review the evidence gap.")
        return dict(decision="abandon", rationale="This candidate missed the gain or validation requirement.")
    if assessment["status"] == "unknown":
        return dict(decision="escalate", rationale="The follow-up criteria lack usable measurements.")
    if assessment["status"] == "pass":
        return dict(decision="conclude", rationale="The validated candidate already satisfies both objectives.")
    return dict(decision="propose", objective=DIRECTION, request=REQUEST,
                rationale="The gain passed but nominal drift exceeded or reached the directional limit.")


def reassess(bundle, review=None):
    """Derive evidence from the export. An optional authored decision supplies intent only."""
    gain = replay(bundle, GAIN)
    parent = gain["identity"]
    attempt = bundle["validation_attempt"]
    outcome = attempt["outcome"]
    assessment = None
    origin = "offline_example" if review is None else "authored"
    if review is None:
        if gain["status"] == "pass":
            assessment = replay(bundle, DIRECTION, bundle)
        review = _recommend(gain, assessment)
    if not isinstance(review, dict):
        raise ValueError("expected a decision object")
    decision = review.get("decision")
    fields = {"decision", "rationale"}
    if decision == "propose":
        fields.update(("objective", "request"))
    if review.keys() != fields:
        raise ValueError("unexpected or missing review fields")
    reason = review["rationale"]

    proposal = None
    if decision == "propose":
        if gain["status"] != "pass":
            raise ValueError("refinement requires a validated gain")
        request = _bound_request(review["request"])
        if assessment is None:
            assessment = replay(bundle, review["objective"], bundle)
        checks = assessment["objective"]["checks"]
        if assessment["status"] != "fail" or any(c["status"] == "unknown" for c in checks):
            raise ValueError("expected a measured, unmet objective")
        if not all(rule["metric"] in ("forward", "abs_lateral", "score")
                   for rule in review["objective"]["all"]):
            raise ValueError("objective needs a candidate metric")
        proposal = dict(
            method="refine_then_validate", source=parent["source"],
            reference_run=parent["run"], objective=review["objective"],
            validation=dict(friction=list(adaptive.CHECKS), upright=True,
                            beat_each=["baseline", "idle"]),
            request=request,
            stop_on=["operator_stop", "admission_refused", "resource_limit",
                     "no_eligible_child", "validation_finished"],
        )
    parent = dict(parent, simulation_only=True, protocol=bundle["protocol"])
    evidence = dict(origin=origin, gain=gain, follow_up=assessment, outcome=outcome["status"],
                    outcome_digest=digest(outcome))
    if outcome["status"] == "refused":
        evidence.update(phase=outcome.get("phase"), error=outcome.get("error"))
    return review_record(parent, decision, reason, evidence, proposal)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--review", type=Path, help="optional authored decision JSON")
    parser.add_argument("--reviews", type=Path, help="retain one decision per parent Run in this directory")
    args = parser.parse_args()
    try:
        review = _read(args.review) if args.review else None
        if args.review and review is None:
            raise ValueError("expected a decision object")
        result = reassess(_read(args.archive), review)
        if args.reviews:
            preserve(args.reviews, result)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError) as error:
        parser.error(f"invalid reassessment: {error}")


if __name__ == "__main__":
    main()
