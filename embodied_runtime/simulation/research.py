"""Read-only, Job-scoped handoff derived from retained simulator evidence."""

from collections import Counter

from . import adaptive, adaptive_protocol, gait, protocol_id


def _better(previous, candidate, metric):
    if previous is None or candidate[metric] > previous[metric]:
        return candidate
    return previous


def _checked(plan, outcome, run):
    """Keep both sides of a comparison, including a losing or fallen candidate."""
    scores = outcome.get("check_scores", {})
    if tuple(outcome.get("check_friction", ())) != adaptive.CHECKS:
        return
    if any(len(scores.get(key, [])) != len(adaptive.CHECKS) for key in ("baseline", "idle")):
        return
    for role, source in zip(("parent", "challenger"), plan.get("sources", [])):
        if len(scores.get(role, [])) != len(adaptive.CHECKS):
            continue
        losses = [mu for mu, score, baseline, idle in zip(
            adaptive.CHECKS, scores[role], scores["baseline"], scores["idle"], strict=True)
            if score is None or baseline is None or idle is None or score <= max(baseline, idle)]
        yield dict(source=source, run=run, failed_or_unproven_at=losses,
                   scores=scores[role], baseline=scores["baseline"])


def research_summary(store, job_id):
    """Scan in Run order with fixed-size state. No agent-authored text sets a score."""
    if store.get_job(job_id) is None:
        raise ValueError("Unknown Job")
    protocols = {protocol_id(), adaptive_protocol()}
    strategies = Counter()
    statuses = Counter()
    excluded = sampled = disqualified = completed = since_gain = incomplete = 0
    training = nominal = confirmed = latest_check = last_search = last_report = None
    for run_id, plan, outcome in store.iter_simulations(job_id):
        if (plan.get("engine") != gait.ENGINE_VERSION or plan.get("model") != gait.MODEL_NAME
                or plan.get("experiment_key", "").partition(":")[0] not in protocols):
            excluded += 1
            continue
        status = outcome["status"]
        statuses[status] += 1
        if status != "completed":
            continue
        completed += 1
        run = f"RUN{run_id}"
        last_report = run_id
        strategy = plan.get("strategy", "explore")
        if strategy == "explore" and not plan["candidates"]:
            strategy = "replay"
        strategies[strategy] += 1
        if strategy in ("validate", "compare"):
            for check in _checked(plan, outcome, run):
                latest_check = check
                if nominal and nominal["source"] == check["source"]:
                    nominal["check"] = check
                if not check["failed_or_unproven_at"]:
                    confirmed = _better(confirmed, dict(check, worst_m=min(check["scores"])), "worst_m")
            continue
        if strategy == "replay":
            continue
        last_search = dict(run=run, strategy=strategy, seed=plan["seed"],
                           sources=plan.get("sources", []), hypothesis=plan["hypothesis"][:200])
        candidates = [row for row in outcome.get("controllers", [])
                      if row.get("controller", "").startswith("candidate_")]
        if (len(candidates) != plan["candidates"] or any(
                "training_score" not in row or "selection" not in row for row in candidates)):
            incomplete += 1
            continue
        since_gain += 1
        for row in candidates:
            name = row["controller"]
            sampled += 1
            if row["training_score"] is None:
                disqualified += 1
                continue
            source = f"{run}/{name}"
            training = _better(training, dict(source=source, worst_m=row["training_score"]), "worst_m")
            if row["selection"] != "selected" or not outcome.get("improved"):
                continue
            score = outcome["evaluation"]["score"]
            if nominal is None or score > nominal["score_m"]:
                nominal = dict(source=source, score_m=score, baseline_m=outcome["baseline"]["score"],
                               parent=plan.get("sources", []), check=None)
                since_gain = 0

    assessment = None
    if last_report is not None:
        prior = store.get_run(last_report)
        if prior and prior.job_id == job_id and prior.result_report:
            assessment = dict(run=f"RUN{last_report}", tail=prior.result_report[-400:])
    if nominal and nominal["check"] is None:
        question = "Does the nominal leader beat both references on all three checks?"
    elif nominal and nominal["check"]["failed_or_unproven_at"]:
        question = "Can refinement recover the nominal leader's weak surfaces without losing its gain?"
    elif confirmed:
        question = "Does the checked lead meet the current objective, and what remains untested?"
    elif training:
        question = "Would testing or refining the strongest upright training sample be informative?"
    else:
        question = "Can a bounded search find an upright candidate?"
    return dict(job_id=job_id, simulation_only=True, attempts=dict(statuses), excluded=excluded,
                completed=completed, strategies=dict(strategies), sampled=sampled,
                disqualified=disqualified, incomplete_searches=incomplete, searches_since_best_gain=since_gain,
                best_training=training, best_nominal_gain=nominal, best_across_checks=confirmed,
                check_friction=list(adaptive.CHECKS), latest_candidate_check=latest_check,
                last_search=last_search, historical_assessment=assessment, open_question=question)
