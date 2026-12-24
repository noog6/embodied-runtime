"""A single operator-approved, profile-scoped TARSBox pilot per Jobs store."""

import asyncio
from datetime import datetime, time, timedelta
from decimal import Decimal
import logging
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import adaptive_protocol, directional, protocol_id
from ..jobs import JobRunStatus
from ..monetary import usd_string

LOG = logging.getLogger(__name__)
USAGE = ("job simulation campaign create <1-7 days> HH:MM [--adaptive] [--hourly] [--directional RUN<n>] | "
         "start | status | pause | resume | stop | report")
OBJECTIVE = ("Seek a 50% improvement in nominal forward minus absolute lateral distance "
             "over the saved TARSBox gait without falling. Simulation only. "
             "Choose one informative search or justified replay from previous evidence. "
             "Report what was learned, limitations and the next experiment. "
             "A promising result still needs validation. Never activate a controller.")


def measured_total(outcomes, field):
    if not outcomes or any(row.get(field) is None for row in outcomes):
        return None
    return sum(row[field] for row in outcomes)


def slot_key(record, now):
    """Local labels intentionally coalesce both folds of a repeated hour."""
    return now.strftime("%Y-%m-%dT%H") if record.get("cadence") == "hourly" else now.date().isoformat()


def eligible_slot(record, now):
    day = now.date().isoformat()
    if not record["first_day"] <= day < record["end_exclusive"]:
        return None
    earliest = time.fromisoformat(record["earliest"])
    if record.get("cadence") == "hourly":
        if now.minute < earliest.minute or (day == record["first_day"] and now.hour < earliest.hour):
            return None
    elif now.time() < earliest:
        return None
    return slot_key(record, now)


class Campaign:
    def __init__(self, app):
        self.app = app
        self.agent = app.profile.identifier
        self.worker = None
        self.deferred = None

    def limits(self, adaptive=False):
        allowance = self.app._simulation_allowance()
        if allowance.usd is None:
            raise ValueError("Configure a daily simulation USD threshold first")
        return dict(timezone=allowance.timezone, cpu_s=allowance.cpu_s, wall_s=allowance.wall_s,
                    usd=usd_string(allowance.usd), protocol=adaptive_protocol() if adaptive else protocol_id())

    def now(self, record):
        return self.app._aware_wall_clock().astimezone(ZoneInfo(record["limits"]["timezone"]))

    def save(self, record):
        self.app.jobs.save_campaign(self.agent, record)
        record["revision"] += 1

    @staticmethod
    def _expired(record, today):
        return record["state"] in ("active", "paused") and today >= record["end_exclusive"]

    def describe(self):
        """Read profile configuration without persisting expiry or claiming a slot."""
        record = self.app.jobs.get_campaign(self.agent)
        if not record:
            return {"state": "none"}
        now = self.now(record)
        today = now.date().isoformat()
        state = "expired" if self._expired(record, today) else record["state"]
        return dict(state=state, job=record["job"], adaptive=record.get("adaptive", False),
                    objective=record["objective"], days=record["days"], earliest=record["earliest"],
                    timezone=record["limits"]["timezone"], first_day=record.get("first_day"),
                    end_exclusive=record.get("end_exclusive"), today=today,
                    cadence=record.get("cadence", "daily"),
                    current_slot=slot_key(record, now),
                    today_slot=record["slots"].get(slot_key(record, now), {}).get("status"),
                    slots_claimed=len(record["slots"]))

    def load(self):
        record = self.app.jobs.get_campaign(self.agent)
        if record and record["state"] in ("active", "paused"):
            today = self.now(record).date().isoformat()
            if self._expired(record, today):
                record["state"] = "expired"
                self.save(record)
        return record

    def command(self, args):
        record = self.load()
        if len(args) >= 3 and args[0] == "create":
            reference_run = None
            if len(args) >= 5 and args[-2] == "--directional":
                if not re.fullmatch(r"RUN[1-9][0-9]{0,18}", args[-1]) or int(args[-1][3:]) >= 2**63:
                    raise ValueError(USAGE)
                reference_run = int(args[-1][3:])
                args = args[:-2]
            flags = set(args[3:])
            if len(flags) != len(args) - 3 or flags - {"--adaptive", "--hourly"}:
                raise ValueError(USAGE)
            adaptive = "--adaptive" in flags
            if record and record["state"] in ("active", "paused", "draft"):
                raise ValueError("Stop the existing campaign first")
            if not re.fullmatch("[1-7]", args[1]) or not re.fullmatch(
                    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", args[2]):
                raise ValueError(USAGE)
            limits = self.limits(adaptive)
            if reference_run:
                run = self.app.jobs.get_run(reference_run)
                if not adaptive or run is None:
                    raise ValueError("Use --adaptive and an existing validation Run")
                job = self.app.simulation_job(run.job_id)
                target = directional.reference(self.app.jobs, job.id, reference_run)
                # Older runtimes reject the changed limits before granting work.
                limits["objective_version"] = "directional-v1"
            else:
                job = self.app.simulation_job()
            record = dict(revision=record["revision"] if record else 0, id=uuid4().hex,
                          job=job.id, state="draft", days=int(args[1]), earliest=args[2],
                          objective=OBJECTIVE, limits=limits, slots={},
                          cadence="hourly" if "--hourly" in flags else "daily")
            if adaptive:
                record.update(adaptive=True, objective=(
                    "Seek a 50% nominal gain over the saved TARSBox gait in simulation only. "
                    "Explore or refine promising upright candidates. Inspect past candidate IDs. "
                    "When nominal gains warrant it, validate or compare them against baseline and idle "
                    "at 0.70, 0.95 and 1.20 friction. Require an upright winner beating both at all three. "
                    "Use one experiment this slot and report evidence and a next step. No deployment."))
            if reference_run:
                record.update(directional=target, objective=directional.objective(target))
            if record["cadence"] == "hourly":
                record["objective"] += " Hourly opportunity. Shared daily budgets apply."
            self.save(record)
            self.deferred = None
        elif len(args) != 1:
            raise ValueError(USAGE)
        elif not record:
            raise ValueError("No campaign. Use " + USAGE)
        elif args[0] in ("status", "report"):
            pass
        else:
            action = args[0]
            transitions = {("draft", "start"): "active", ("active", "pause"): "paused",
                           ("paused", "resume"): "active", ("active", "stop"): "stopped",
                           ("paused", "stop"): "stopped", ("draft", "stop"): "stopped"}
            state = transitions.get((record["state"], action))
            if not state:
                raise ValueError("Invalid campaign transition. Use " + USAGE)
            if state == "active":
                self.check_configuration(record)
            if action == "resume" and self.report(record)["target_runs"]:
                raise ValueError("Target already met. Stop and review this campaign.")
            if action == "start":
                day = self.now(record).date()
                record.update(first_day=day.isoformat(),
                              end_exclusive=(day + timedelta(days=record["days"])).isoformat())
            record["state"] = state
            self.save(record)
            self.deferred = None
            if state != "active" and self.worker and not self.worker.done():
                self.worker.cancel()
        result = dict(record, cadence=record.get("cadence", "daily"),
                      deferred=self.deferred if record["state"] == "active" else None)
        if args[0] == "report":
            result.update(self.report(record))
            if record.get("cadence") == "hourly":
                # Keep up to 168 trials within the local console frame. Full
                # experiment evidence remains available by exact run ID.
                fields = ("slot", "run", "status", "run_status", "nominal_gain_pct",
                          "nominal_target_met", "target_met")
                result["trials"] = [{k: t[k] for k in fields if k in t} |
                                    {"experiment": t.get("outcome", {}).get("status")}
                                    for t in result["trials"]]
            days = {key[:10] for key in record["slots"]} | set(record.get("first_blocked", {}))
            result["shared_daily_usage"] = {}
            for day in sorted(days):
                with self.app.jobs.simulation_day(day) as usage:
                    result["shared_daily_usage"][day] = usage.copy()
        return result

    def check_configuration(self, record):
        if record.get("cadence", "daily") not in ("daily", "hourly"):
            raise ValueError("Unknown campaign cadence")
        expected = self.limits(record.get("adaptive", False))
        if "directional" in record:
            target = record["directional"]
            if not record.get("adaptive") or target != directional.reference(
                    self.app.jobs, record["job"], target["validation_run"]):
                raise ValueError("Directional reference changed")
            expected["objective_version"] = "directional-v1"
        if record["limits"] != expected:
            raise ValueError("Campaign limits, timezone or protocol changed")
        job = self.app.simulation_job(record["job"])
        if not job.enabled:
            raise ValueError("Campaign Job disabled")
        return job

    def latest_met_target(self, record):
        # Earlier slots were checked before the next grant. Only the last
        # claim can have an outcome committed just before interruption.
        if not record["slots"]:
            return False
        key = max(record["slots"])
        latest = dict(record, slots={key: record["slots"][key]})
        return bool(self.report(latest)["target_runs"])

    def report(self, record):
        trials = []
        for key, slot in record["slots"].items():
            item = dict(day=key[:10], slot=key, **slot)
            trials.append(item)
            if "run" not in slot:
                continue
            run = self.app.jobs.get_run(slot["run"])
            if not run or run.job_id != record["job"]:
                continue
            item.update(run_status=run.status.value, summary=run.outcome_summary or run.error_summary,
                        assessment_excerpt=(run.result_report or "")[:600])
            attempts = self.app.jobs.simulation_history(record["job"], run_id=run.id)
            if not attempts:
                continue
            outcome = attempts[0]["outcome"]
            item.update(plan=attempts[0]["plan"], outcome=outcome)
            if outcome["status"] == "completed" and outcome.get("improved"):
                baseline, evaluation = outcome["baseline"], outcome["evaluation"]
                nominal = not evaluation["fallen"] and evaluation["score"] >= 1.5 * baseline["score"]
                if baseline["score"] > 0:
                    item["nominal_gain_pct"] = 100 * (evaluation["score"] / baseline["score"] - 1)
                if record.get("adaptive"):
                    if "directional" in record:
                        nominal = directional.nominal_pass(record["directional"], evaluation)
                        item["nominal_target_met"] = nominal
                        item["target_met"] = nominal and directional.validated(item["plan"], outcome)
                        continue
                    item["nominal_target_met"] = nominal
                    item["target_met"] = (nominal and item["plan"].get("strategy") in ("validate", "compare")
                                          and outcome.get("beats_references_everywhere") is True)
                else:
                    item["target_met"] = nominal
        costs = [t["outcome"] for t in trials if t.get("outcome", {}).get("status") == "completed"]
        claimed_days = {t["day"] for t in trials}
        return dict(trials=trials, experiments_completed=len(costs),
                    measured_cpu_s=measured_total(costs, "cpu_s"),
                    measured_wall_s=measured_total(costs, "wall_s"),
                    target_runs=[t["run"] for t in trials if t.get("target_met")],
                    missed_days=record["days"] - len(claimed_days) if record["state"] == "expired" else None)

    def record_budget_block(self, record, now):
        """Record the first observed denial per local day and limit, never a grant."""
        budget = self.app.simulation_budget()
        day = now.date().isoformat()
        if budget["day"] != day or not budget["new_episode_blocked"]:
            return
        reasons = [name for name in ("cpu", "wall") if budget[name + "_remaining_s"] < 1]
        if Decimal(budget["known_usd"]) >= Decimal(record["limits"]["usd"]):
            reasons.append("cognition")
        if not budget["cost_complete"]:
            reasons.append("incomplete_cost")
        blocked = record.setdefault("first_blocked", {}).setdefault(day, {})
        missing = set(reasons) - blocked.keys()
        if missing:
            blocked.update({reason: now.isoformat() for reason in sorted(missing)})
            self.save(record)

    def authorize(self, run_id, campaign_id):
        record = self.load()
        if not record or record["id"] != campaign_id or record["state"] != "active":
            raise RuntimeError("Campaign no longer active")
        key = eligible_slot(record, self.now(record))
        slot = record["slots"].get(key, {})
        if (slot.get("status") != "claimed" or slot.get("run") != run_id
                or key != max(record["slots"], default="")):
            raise RuntimeError("Campaign occurrence expired")
        self.check_configuration(record)
        return record

    async def coordinate(self):
        while True:
            await asyncio.sleep(self.app.options.jobs_scheduler_poll_seconds)
            try:
                if self.worker is None or self.worker.done():
                    self.worker = asyncio.create_task(self.offer())
                    try:
                        await asyncio.shield(self.worker)
                    except asyncio.CancelledError:
                        if asyncio.current_task().cancelling():
                            self.worker.cancel()
                            await asyncio.gather(self.worker, return_exceptions=True)
                            raise
            except Exception:
                LOG.exception("[CAMPAIGN] offer failed")

    async def offer(self):
        app = self.app
        record = self.load()
        if not record or record["state"] != "active":
            return
        now = self.now(record)
        key = eligible_slot(record, now)
        if key is None or key <= max(record["slots"], default=""):
            return
        if reason := app.job_admission_block(campaign_job_id=record["job"]):
            self.deferred = reason
            return
        try:
            # Recover a successful result committed just before a process interruption.
            if self.latest_met_target(record):
                record["state"] = "target_met"
                self.save(record)
                return
            job = self.check_configuration(record)
        except (ValueError, RuntimeError) as error:
            self.deferred = str(error)
            return
        try:
            app.check_simulation_admission()
        except (ValueError, RuntimeError) as error:
            self.deferred = str(error)
            self.record_budget_block(record, now)
            return
        self.deferred = None
        # Persist the claim before creating a Run. A crash costs one slot, never a second grant.
        slot = record["slots"][key] = dict(status="claimed")
        self.save(record)
        run_id = None
        try:
            binding = app._grant_simulation(job, adaptive=record.get("adaptive", False))
            run_id = slot["run"] = binding.run.id
            self.save(record)
            self.authorize(run_id, record["id"])
            midnight = datetime.combine(now.date() + timedelta(days=1), time.min, now.tzinfo)
            async with asyncio.timeout(midnight.timestamp() - self.now(record).timestamp()):
                await app.run_campaign_episode(run_id, record)
        finally:
            if run_id is not None:
                context = app._context_for_run(run_id)
                if context is not None:
                    context.simulation_authorized = False
                    app._finish_job_run_context(context, JobRunStatus.STOPPED,
                                                "Campaign episode ended", result_report=None)
            current = self.load()
            if current and current["id"] == record["id"]:
                current["slots"][key]["status"] = "closed" if run_id else "failed"
                if current["state"] == "active":
                    if self.latest_met_target(current):
                        current["state"] = "target_met"
                    elif current.get("cadence") == "hourly":
                        tomorrow = (now.date() + timedelta(days=1)).isoformat()
                        if now.hour == 23 and tomorrow == current["end_exclusive"]:
                            current["state"] = "finished"
                    elif len(current["slots"]) == current["days"]:
                        current["state"] = "finished"
                self.save(current)
