"""Bounded, read-only comparison evidence for operator dialogue."""

from datetime import UTC, datetime
import json
import sqlite3

from .catalog import MAX_ID
from .model import JobRun, MAX_RECENT_JOB_RESULTS
from .store import JobStore


def _excerpt(run: JobRun) -> dict[str, object]:
    item: dict[str, object] = {
        "run_id": f"RUN{run.id}",
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }
    for key, text, cap in (("summary", run.outcome_summary, 500),
                           ("report", run.result_report, 1200)):
        item[key] = text[:cap] if text is not None else None
        item[f"{key}_chars"] = len(text) if text is not None else None
        item[f"{key}_truncated"] = text is not None and len(text) > cap
    return item


def inspect_recent_results(store: JobStore, arguments: str, now: datetime) -> dict[str, object]:
    try:
        args = json.loads(arguments)
        if not isinstance(args, dict) or set(args) != {"job_id", "limit"}:
            raise ValueError
        job_id, limit = args["job_id"], args["limit"]
        if type(job_id) is not int or not 1 <= job_id <= MAX_ID:
            raise ValueError
        if type(limit) is not int or not 1 <= limit <= MAX_RECENT_JOB_RESULTS:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        return {"status": "rejected", "reason": "invalid_recent_results_request"}

    try:
        job = store.get_job(job_id)
        if job is None:
            return {"status": "not_found", "reason": "job_not_found", "job_id": job_id}
        runs, has_more = store.recent_completed_runs(job_id, limit)
    except (sqlite3.Error, RuntimeError, ValueError, TypeError, OSError):
        return {"status": "unavailable", "reason": "job_results_unavailable"}

    return {
        "status": "ok", "source": "durable_job_store",
        "retrieved_at": now.astimezone(UTC).isoformat(),
        "record_authority": "runtime", "content_provenance": "cognition_work_product",
        "content_authority": "historical_non_authoritative",
        "job": {"id": job.id, "name": job.name},
        "coverage": {
            "requested": limit, "returned": len(runs), "has_more": has_more,
            "order": "run_id_desc", "scope": "completed_non_trial",
            "activation": "all_sources_including_manual_origin_unknown",
        },
        "results": [_excerpt(run) for run in runs],
    }
