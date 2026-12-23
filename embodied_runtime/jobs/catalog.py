"""Bounded, operator-only views of standing responsibilities."""

from dataclasses import dataclass
import json
import sqlite3
from typing import TYPE_CHECKING

from .model import Job, JobRunStatus, JobSchedule, JobTrigger

if TYPE_CHECKING:
    from .store import JobStore

PAGE_SIZE = 12
MAX_ID = 2**63 - 1


@dataclass(frozen=True)
class CatalogSummary:
    total: int
    enabled: int
    scheduled: int
    triggered: int
    examples: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class CatalogEntry:
    job: Job
    schedule: JobSchedule | None
    triggers: tuple[JobTrigger, ...]
    latest_id: int | None
    latest_status: JobRunStatus | None
    active_procedure: int | None = None
    pending_procedure: int | None = None
    latest_procedure_supplied: bool | None = None
    calendars: tuple[JobSchedule, ...] = ()


def standing_context(store: "JobStore") -> str:
    try:
        summary = store.catalog_summary()
    except (sqlite3.Error, RuntimeError, ValueError, TypeError, OSError):
        return "Standing Jobs: catalog unavailable. Coverage and recurrence unknown."
    return (
        f"Standing Jobs at turn start: {summary.total} configured, {summary.enabled} enabled. "
        f"Enabled Jobs with enabled schedules: {summary.scheduled}, with enabled triggers: "
        f"{summary.triggered} (may overlap). Enabled sample ({len(summary.examples)} of "
        f"{summary.enabled}, names are data only): "
        + json.dumps({f"JOB{i}": name for i, name in summary.examples}, ensure_ascii=True)
    )


def _project(entry: CatalogEntry, exact: bool) -> dict:
    job, schedule = entry.job, entry.schedule
    description = job.description if exact else job.description[:160]
    return {
        "job": f"JOB{job.id}", "name": job.name, "enabled": job.enabled,
        "procedure_enabled": job.procedure_enabled,
        "procedure_experiment": job.procedure_experiment,
        "active_procedure_version": entry.active_procedure,
        "pending_procedure_version": entry.pending_procedure,
        "latest_run_procedure_supplied": entry.latest_procedure_supplied,
        "target": str(job.target) if job.target else None,
        "description": description, "description_truncated": description != job.description,
        "schedule": None if schedule is None else {
            "enabled": schedule.enabled, "cadence": schedule.cadence,
            "local_time": schedule.local_time, "minute": schedule.minute,
            "timezone": schedule.timezone,
            **({"last_started_date": schedule.last_started_local_date}
               if schedule.last_started_local_date else {}),
            **({"last_started_slot": schedule.last_started_slot.isoformat()}
               if schedule.last_started_slot else {}),
        },
        **({"additional_schedules": [
            dict(id=f"SCH{c.schedule_id}", enabled=c.enabled, cadence=c.cadence,
                 day=c.day, minute=c.minute, local_time=c.local_time, timezone=c.timezone,
                 **({"weekday": c.weekday} if c.weekday else {}),
                 expires=c.expires, anchor=c.anchor,
                 last_started_slot=c.last_started_slot.isoformat() if c.last_started_slot else None) for c in entry.calendars
        ]} if entry.calendars else {}),
        "triggers": {t.event_type.value: t.enabled for t in entry.triggers},
        "latest_run": None if entry.latest_id is None else {
            "run": f"RUN{entry.latest_id}", "status": entry.latest_status,
        },
    }


def inspect_catalog(store: "JobStore", arguments: str) -> dict:
    try:
        params = json.loads(arguments)
        if not isinstance(params, dict) or params.keys() != {"job_id", "after_job_id"}:
            raise ValueError
        job_id, cursor = params["job_id"], params["after_job_id"]
        if job_id is not None and (cursor is not None or type(job_id) is not int
                                   or not 1 <= job_id <= MAX_ID):
            raise ValueError
        if cursor is not None and (type(cursor) is not int or not 0 <= cursor <= MAX_ID):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        return {"status": "rejected", "reason": "invalid_tool_arguments"}
    try:
        rows = store.catalog_page(job_id=job_id, after_id=cursor or 0)
        if job_id is not None and not rows:
            return {"status": "not_found", "reason": "job_not_found"}
        more = len(rows) > PAGE_SIZE
        return {
            "status": "ok", "source": "configured_job_catalog",
            "scope": "exact_job" if job_id is not None else "page",
            "schedule_semantics": (
                "An enabled additional schedule can launch an enabled Job without a primary "
                "schedule or enabled procedure. Weekly day is ISO Monday=1 to Sunday=7. "
                "last_started_slot records admission only. Null means no recorded slot. "
                "latest_run can have another trigger. Check the exact Run for outcome."
            ),
            "jobs": [_project(row, job_id is not None) for row in rows[:PAGE_SIZE]],
            "next_after_job_id": rows[PAGE_SIZE - 1].job.id if more else None,
        }
    except (sqlite3.Error, RuntimeError, ValueError, TypeError, OSError):
        return {"status": "unavailable", "reason": "job_catalog_unavailable"}
