"""Cog's automatic admission policy and read-only Rocker investigation."""
from dataclasses import dataclass
import logging
import os
import time

from . import motor_order, rocker_status
from .model import JobRunStatus

LOG = logging.getLogger(__name__)


def compute(job):
    return job.description.split(maxsplit=1)[:1] == ["[compute]"]


def pressure(app):
    """Use recent host readings. An unknown budget cannot admit heavy work."""
    monitor = app._platform_monitor
    if monitor.thermal_warning_active or monitor.memory_pressure_active:
        return "platform_pressure"
    host = app.runtime_state.platform
    cores = os.process_cpu_count()
    if (host is None or not host.load_averages or not cores
            or host.memory_available_bytes is None
            or not 0 <= time.monotonic() - host.captured_monotonic <= max(
                90, 2 * monitor.policy.interval_seconds)):
        return "capacity_unknown"
    if host.memory_available_bytes < 2 * 1024**3:
        return "memory_reserve"
    if host.load_averages[0] >= cores:
        return "cpu_saturated"
    return None


def block(app, job=None, *, owner=None):
    reason = _reason(app, job, owner)
    if reason:
        app._last_workload_deferral = {
            "job_id": job.id if job else None,
            "workload": "campaign" if job is None else "motor_order" if motor_order.is_order(job.name) else "compute",
            "reason": reason, "observed_at": app._aware_wall_clock().isoformat(),
        }
    return reason


def _reason(app, job, owner):
    if app.profile.identifier != "cog":
        return None
    if job is not None:
        if motor_order.is_order(job.name):
            return "manual_order_only"
        if not compute(job):
            return None
    for item in app._job_execution_contexts.values():
        if item is owner:
            continue
        other = item.binding.job
        if item.simulation_authorized or motor_order.is_order(other.name):
            return "experiment_live"
        if item.active_work_task is not None and compute(other):
            return "compute_busy"
    return pressure(app)


def watching(context):
    return (context.active_work_task is not None and context.execution_state != "stopping"
            and not context.rocker_reply_received
            and context.binding.job.name == motor_order.motor_rocker.NAME
            and context.binding.run.status is JobRunStatus.RUNNING)


@dataclass(frozen=True)
class Check:
    status: str
    since: float
    quarter: int
    event: str | None
    advice: str


def investigate(previous, sample, now):
    status = sample["status"]
    since = previous.since if previous and previous.status == status else now
    quarter = previous.quarter if previous else 0
    event = None
    advice = "Wait for verified results."
    if status in ("quiet", "stale", "unavailable"):
        advice = {"quiet": "Check worker activity. Progress is quiet, a stall is unconfirmed.",
                  "stale": "Check telemetry freshness. Worker progress is unknown.",
                  "unavailable": "Check grant and observer availability. Progress is unknown."}[status]
        if status == "quiet":
            host = sample.get("host_at_sample", {})
            free = host.get("disk_free_bytes")
            cpu = host.get("cpu_pct")
            if free is not None and free < 1024**3:
                advice = "Under 1 GiB disk free. Check storage. A stall is unconfirmed."
            elif cpu is not None:
                advice = f"Quiet ledger, host CPU {cpu}%. Check worker activity. A stall is unconfirmed."
        if status != "unavailable" and now - since >= 60:
            event = status
    elif status == "observed":
        reached = 4 * sample["completed"] // sample["total"]
        if reached > quarter:
            quarter = reached
            event = f"p{quarter * 25}"
        advice = "Continue observing."
    return Check(status, since, quarter, event, advice)


def poll(app):
    for ctx in tuple(app._job_execution_contexts.values()):
        if not watching(ctx):
            continue
        try:
            sample = rocker_status.snapshot(ctx.binding)
            prior = ctx.rocker_check
            check = investigate(prior, sample, app._monotonic())
            ctx.rocker_check = check
            if not prior or check.status != prior.status or check.event != prior.event:
                LOG.info("[JOBS] RUN%s supervision=%s event=%s advice=%s",
                         ctx.run_id, check.status, check.event, check.advice)
            if check.event:
                app.job_notices.rocker_event(ctx, check.event)
        except Exception:
            LOG.exception("[JOBS] RUN%s supervision unavailable", ctx.run_id)


def message(app, job_id, occurrence):
    """Re-read the exact live binding and grant immediately before SMS claim."""
    if app.profile.identifier != "cog":
        return None
    for ctx in app._job_execution_contexts.values():
        if ctx.job_id != job_id or not watching(ctx):
            continue
        check = ctx.rocker_check
        if not check or not check.event or occurrence != f"RUN{ctx.run_id}-{ctx.task_id}-{check.event}":
            continue
        sample = rocker_status.snapshot(ctx.binding)
        if sample["status"] != check.status:
            return None
        prefix = f"JOB{job_id} RUN{ctx.run_id}"
        if check.event in ("quiet", "stale"):
            return f"{prefix}. {investigate(check, sample, app._monotonic()).advice} No action taken."
        if 4 * sample["completed"] // sample["total"] != check.quarter:
            return None
        return (f"{prefix} estimated {sample['completed']}/{sample['total']} trials. "
                "Await verified results.")
    return None
