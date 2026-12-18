"""A single operator-approved, profile-scoped TARSBox pilot per Jobs store."""

import asyncio
from datetime import datetime, time, timedelta
import logging
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import adaptive_protocol, protocol_id
from ..jobs import JobRunStatus
from ..monetary import usd_string

LOG = logging.getLogger(__name__)
USAGE = ("job simulation campaign create <1-7 days> HH:MM [--adaptive] | "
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
        today = self.now(record).date().isoformat()
        state = "expired" if self._expired(record, today) else record["state"]
        return dict(state=state, job=record["job"], adaptive=record.get("adaptive", False),
                    objective=record["objective"], days=record["days"], earliest=record["earliest"],
                    timezone=record["limits"]["timezone"], first_day=record.get("first_day"),
                    end_exclusive=record.get("end_exclusive"), today=today,
                    today_slot=record["slots"].get(today, {}).get("status"),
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
        adaptive = len(args) == 4 and args[3] == "--adaptive"
        if (len(args) == 3 or adaptive) and args[0] == "create":
            if record and record["state"] in ("active", "paused", "draft"):
                raise ValueError("Stop the existing campaign first")
            if not re.fullmatch("[1-7]", args[1]) or not re.fullmatch(
                    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", args[2]):
                raise ValueError(USAGE)
            limits = self.limits(adaptive)
            job = self.app.simulation_job()
            record = dict(revision=record["revision"] if record else 0, id=uuid4().hex,
                          job=job.id, state="draft", days=int(args[1]), earliest=args[2],
                          objective=OBJECTIVE, limits=limits, slots={})
            if adaptive:
                record.update(adaptive=True, objective=(
                    "Seek a 50% nominal gain over the saved TARSBox gait in simulation only. "
                    "Explore or refine promising upright candidates. Inspect past candidate IDs. "
                    "When nominal gains warrant it, validate or compare them against baseline and idle "
                    "at 0.70, 0.95 and 1.20 friction. Require an upright winner beating both at all three. "
                    "Use one experiment today and report evidence and a next step. No deployment."))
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
        result = dict(record, deferred=self.deferred if record["state"] == "active" else None)
        if args[0] == "report":
            result.update(self.report(record))
        return result

    def check_configuration(self, record):
        if record["limits"] != self.limits(record.get("adaptive", False)):
            raise ValueError("Campaign limits, timezone or protocol changed")
        job = self.app.simulation_job(record["job"])
        if not job.enabled:
            raise ValueError("Campaign Job disabled")
        return job

    def report(self, record):
        trials = []
        for day, slot in record["slots"].items():
            item = dict(day=day, **slot)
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
                if record.get("adaptive"):
                    item["nominal_target_met"] = nominal
                    item["target_met"] = (nominal and item["plan"].get("strategy") in ("validate", "compare")
                                          and outcome.get("beats_references_everywhere") is True)
                else:
                    item["target_met"] = nominal
        costs = [t["outcome"] for t in trials if t.get("outcome", {}).get("status") == "completed"]
        return dict(trials=trials, experiments_completed=len(costs),
                    measured_cpu_s=measured_total(costs, "cpu_s"),
                    measured_wall_s=measured_total(costs, "wall_s"),
                    target_runs=[t["run"] for t in trials if t.get("target_met")],
                    missed_days=record["days"] - len(trials) if record["state"] == "expired" else None)

    def authorize(self, run_id, campaign_id):
        record = self.load()
        if not record or record["id"] != campaign_id or record["state"] != "active":
            raise RuntimeError("Campaign no longer active")
        day = self.now(record).date().isoformat()
        if record["slots"].get(day, {}).get("run") != run_id:
            raise RuntimeError("Campaign occurrence expired")
        self.check_configuration(record)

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
        day = now.date().isoformat()
        if (day < record["first_day"] or day <= max(record["slots"], default="")
                or now.time() < time.fromisoformat(record["earliest"])):
            return
        if (app.active_goal or app.job_execution_contexts or app.job_work_slots_occupied
                or app.episode_coordinator.operator_waiting
                or app.episode_coordinator.current_operator or app.episode_coordinator.general_autonomous_active):
            self.deferred = "busy"
            return
        try:
            # Recover a successful result committed just before a process interruption.
            if self.report(record)["target_runs"]:
                record["state"] = "target_met"
                self.save(record)
                return
            job = self.check_configuration(record)
            app.check_simulation_admission()
        except (ValueError, RuntimeError) as error:
            self.deferred = str(error)
            return
        self.deferred = None
        # Persist the claim before creating a Run. A crash costs one slot, never a second grant.
        slot = record["slots"][day] = dict(status="claimed")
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
                current["slots"][day]["status"] = "closed" if run_id else "failed"
                if current["state"] == "active":
                    if self.report(current)["target_runs"]:
                        current["state"] = "target_met"
                    elif len(current["slots"]) == current["days"]:
                        current["state"] = "finished"
                self.save(current)
