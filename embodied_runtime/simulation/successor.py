"""One operator-delegated follow-up on the terminal campaign's existing Job."""

import asyncio
from dataclasses import asdict
from datetime import datetime, time, timedelta
from decimal import Decimal
import re

from embodied_runtime.investigations import digest
from embodied_runtime.jobs import JobRunStatus
from embodied_runtime.observability import EPISODE_COSTS
from . import _resolve_source, adaptive_protocol
from .reassess import reassess
from .replay import replay
from .resources import Limits


HOURS = 6
SPACING = 3600
LIVE = {"offered", "refining", "waiting", "validating"}
USAGE = ("job simulation campaign preview JOB<n> RUN<n> | "
         "delegate JOB<n> RUN<n> <preview-id> | revoke JOB<n> RUN<n>")


def bundle(campaign, record, run):
    """Resolve an exact validation from trusted Job history, never an imported review."""
    store = campaign.app.jobs
    job = record["job"]
    rows = store.simulation_history(job, run_id=run)
    if not rows or rows[0]["plan"].get("strategy") != "validate":
        raise ValueError("Expected a validation Run")
    sources = rows[0]["plan"].get("sources")
    if not isinstance(sources, list) or len(sources) != 1 or not isinstance(sources[0], str):
        raise ValueError("Invalid validation source")
    source = sources[0]
    return dict(simulation_only=True, agent=campaign.agent, job=job, source=source,
                parameters=_resolve_source(store, job, run, source),
                protocol=adaptive_protocol(), validation_attempt=rows[0])


def preview(campaign, record, run):
    if (record["state"] != "target_met" or not record.get("adaptive")
            or not record["slots"] or record["slots"][max(record["slots"])].get("run") != run):
        raise ValueError("Expected the current adaptive campaign's terminal win")
    job = campaign.check_configuration(record)
    result = campaign.app.jobs.get_run(run)
    if not result or result.job_id != job.id or result.status != JobRunStatus.COMPLETED:
        raise ValueError("Expected a completed validation on this Job")
    parent = bundle(campaign, record, run)
    try:
        review = reassess(parent)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Invalid validation evidence") from exc
    if review["decision"] != "propose":
        raise ValueError("No eligible successor: " + review["decision"])
    evaluation = parent["validation_attempt"]["outcome"]["evaluation"]
    scope = dict(agent=campaign.agent, job=job.id, updated=job.updated_at.isoformat(),
                 carry_forward=job.carry_forward_enabled, worker=asdict(Limits.load()),
                 forward_m=evaluation["forward_m"], lateral_m=evaluation["lateral_m"],
                 campaign=record["id"], run=run, limits=record["limits"],
                 hours=HOURS, spacing_seconds=SPACING, proposal=review["proposal"],
                 rationale=review["rationale"], evidence=digest(parent))
    return dict(scope, preview_id=digest(scope), authorized=False)


def command(campaign, record, args):
    action = args[0]
    if (len(args) != (4 if action == "delegate" else 3) or not record
            or args[1] != f"JOB{record['job']}" or not re.fullmatch(r"RUN[1-9][0-9]{0,17}", args[2])):
        raise ValueError(USAGE)
    run = int(args[2][3:])
    grant = record.get("successor")
    if action == "revoke":
        if not grant or grant["run"] != run or grant["state"] not in LIVE:
            raise ValueError("No outstanding delegation for this Run")
        grant["state"] = "revoked"
        campaign.save(record)
        if campaign.worker and not campaign.worker.done():
            campaign.worker.cancel()
        return grant
    if grant:
        raise ValueError("Successor already delegated. Check campaign status.")
    scope = preview(campaign, record, run)
    if action == "preview":
        return scope
    if action != "delegate" or args[3] != scope["preview_id"]:
        raise ValueError("Stale or incorrect preview")
    now = campaign.now(record)
    grant = dict(run=run, preview_id=scope["preview_id"], state="offered",
                 issued=now.timestamp(), expires=now.timestamp() + scope["hours"] * 3600,
                 day=now.date().isoformat(), proposal=scope["proposal"], runs=[],
                 forward_m=scope["forward_m"], lateral_m=scope["lateral_m"])
    record["successor"] = grant
    campaign.save(record)
    return grant


def active(record):
    return record and record.get("successor", {}).get("state") in LIVE


def check(campaign, record, *, dispatch=False):
    grant = record["successor"]
    now = campaign.now(record)
    if (not grant["issued"] <= now.timestamp() < grant["expires"]
            or grant["expires"] != grant["issued"] + HOURS * 3600):
        raise ValueError("Delegation outside time window")
    scope = preview(campaign, record, grant["run"])
    if (scope["preview_id"] != grant["preview_id"]
            or any(grant[k] != scope[k] for k in ("proposal", "forward_m", "lateral_m"))):
        raise ValueError("Delegation scope changed")
    request = grant["proposal"]["request"]
    limits = Limits.load()
    if (limits.cpu_s * 2 > request["cpu_s"] or limits.wall_s * 2 > request["wall_s"]):
        raise ValueError("Worker limits exceed request")
    # Count all shared simulation spending on touched local days, including
    # before delegation. Midnight cannot replenish the successor threshold.
    allowance = campaign.app._simulation_allowance()
    total = Decimal(0)
    for day in {grant["day"], allowance.day}:
        with campaign.app.jobs.simulation_day(day) as usage:
            usage = usage.copy()
            if dispatch and day == allowance.day:
                if usage.get("open_episodes") != 1:
                    raise ValueError("Unexpected open episode count")
                usage["open_episodes"] = 0
            view = allowance.describe(usage)
            if not view["cost_complete"] or usage.get("open_workers"):
                raise ValueError("Incomplete shared accounting")
            total += Decimal(view["known_usd"])
    if dispatch:
        for _, amount in EPISODE_COSTS.get() or ():
            if amount is None:
                raise ValueError("Unpriced cognition")
            total += amount
    if total >= min(allowance.usd, Decimal(request["cognition_micro_usd"]) / 1_000_000):
        raise ValueError("Successor cognition threshold reached")


def authorize(campaign, record, run, plan):
    grant = record["successor"]
    if (grant["state"] not in ("refining", "validating") or grant["runs"][-1] != run
            or campaign.app.jobs.simulation_history(record["job"], run_id=run)):
        raise ValueError("No outstanding successor experiment")
    check(campaign, record, dispatch=True)
    campaign.app._require_routine_budget()
    if grant["state"] == "refining":
        allowed = (plan.get("strategy") == "refine" and plan["sources"] == [grant["proposal"]["source"]]
                   and plan["intent"] != "replicate"
                   and plan["candidates"] <= grant["proposal"]["request"]["candidates"])
    else:
        allowed = (plan.get("strategy") == "validate" and plan["sources"][0] in grant["children"]
                   and _unchanged(campaign, record))
    if not allowed:
        raise ValueError("Outside delegated scope")


def _refinement(campaign, record, run):
    return digest(campaign.app.jobs.simulation_history(record["job"], run_id=run, include_controllers=True))


def _unchanged(campaign, record):
    grant = record["successor"]
    return grant["refinement_digest"] == _refinement(campaign, record, grant["runs"][0])


def _children(campaign, record, run):
    store = campaign.app.jobs
    rows = store.simulation_history(record["job"], run_id=run)
    if len(rows) != 1 or rows[0]["outcome"]["status"] != "completed":
        return []
    children = []
    for index in range(1, rows[0]["plan"]["candidates"] + 1):
        source = f"RUN{run}/candidate_{index}"
        try:
            _resolve_source(store, record["job"], run + 1, source)
        except ValueError:
            continue
        children.append(source)
    return children


def _objective(grant):
    proposal = grant["proposal"]
    if grant["state"] == "refining":
        step = f"Choose whether to refine {proposal['source']} once with a fresh seed and up to four candidates."
    else:
        step = f"Inspect the refinement. Choose whether to validate one eligible child from {grant['children']}."
    return (f"One delegated simulation-only investigation. {step} You can decline by reporting without "
            f"simulating. Reference RUN{grant['run']} moved {grant['forward_m']} m forward and "
            f"{grant['lateral_m']} m laterally. Retain at least 80% of its forward travel at nominal friction, "
            "with absolute lateral drift strictly below 10% of own forward travel. Stay upright and "
            "beat both references at all three checks. No deployment or scheduling.")


async def offer(campaign, record):
    app, grant = campaign.app, record["successor"]
    now = campaign.now(record)
    if grant["state"] not in ("offered", "waiting") or now.timestamp() < grant.get("next_at", 0):
        return
    if grant["state"] == "waiting":
        if not _unchanged(campaign, record):
            grant.update(state="blocked", reason="Refinement evidence changed")
            campaign.save(record)
            return
    if app.job_admission_block(campaign_job_id=record["job"]):
        return
    try:
        check(campaign, record)
        app.check_simulation_admission()
        job = campaign.check_configuration(record)
    except (ValueError, RuntimeError) as exc:
        grant.update(state="blocked", reason=str(exc))
        campaign.save(record)
        return
    # CAS before creating a Run. An interrupted claim is never offered again.
    grant["state"] = "refining" if grant["state"] == "offered" else "validating"
    campaign.save(record)
    run = None
    completed = False
    try:
        run = app._grant_simulation(job, adaptive=True).run.id
        grant["runs"].append(run)
        campaign.save(record)
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min, now.tzinfo)
        deadline = min(grant["expires"], midnight.timestamp())
        episode = dict(record, objective=_objective(grant),
                       slots={str(i): {"run": r} for i, r in enumerate([grant["run"], *grant["runs"]])},
                       days=1, end_exclusive=midnight.date().isoformat())
        async with asyncio.timeout(deadline - campaign.now(record).timestamp()):
            await app.run_campaign_episode(run, episode)
        completed = True
    finally:
        if run is not None:
            context = app._context_for_run(run)
            if context is not None:
                context.simulation_authorized = False
                app._finish_job_run_context(context, JobRunStatus.STOPPED,
                                            "Successor episode ended", result_report=None)
        current = campaign.load()
        if current and current["id"] == record["id"] and current["revision"] == record["revision"]:
            _finish(campaign, current, run, completed)


def _finish(campaign, record, run, completed):
    grant = record["successor"]
    try:
        if not completed:
            grant["state"] = "interrupted"
        elif not (rows := campaign.app.jobs.simulation_history(record["job"], run_id=run)):
            grant["state"] = "no_experiment"
        elif rows[0]["outcome"]["status"] != "completed":
            grant.update(state="inconclusive", experiment=rows[0]["outcome"]["status"])
        elif grant["state"] == "refining":
            children = _children(campaign, record, run)
            if children:
                check(campaign, record)
                grant.update(state="waiting", children=children, refinement_digest=_refinement(campaign, record, run),
                             next_at=campaign.now(record).timestamp() + SPACING)
            else:
                grant["state"] = "no_eligible_child"
        else:
            result = replay(bundle(campaign, record, run), grant["proposal"]["objective"],
                            bundle(campaign, record, grant["run"]))
            grant.update(state="finished", verdict=result["status"], checks=result["objective"]["checks"],
                         validation=result["validation"])
    except (ValueError, RuntimeError, KeyError, TypeError) as exc:
        grant.update(state="blocked", reason=str(exc))
    campaign.save(record)
