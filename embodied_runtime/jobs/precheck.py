"""Conservative reuse of an explicitly opted-in runtime readiness review."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging

from .model import JobRunStatus, JobTriggerType

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Review:
    generation: str
    fingerprint: str
    ignore_vision_failures: bool = False


@dataclass(frozen=True)
class Decision:
    reason: str
    review: Review | None = None
    guidance: str = ""


def guidance(store, job):
    """Read durable guidance without rendering age or occurrence-specific timestamps."""
    if job.procedure_experiment:
        return "procedure_experiment", {}, ""
    if not (job.carry_forward_enabled or job.procedure_enabled):
        return None, {}, ""
    definition = store.focus_definition_identity(job.id)
    fields = {"definition": definition}
    labels = []
    if job.carry_forward_enabled:
        focus = store.get_focus(job.id)
        if focus is None:
            labels.append("no focus")
        elif focus.definition_identity != definition:
            return "focus_definition_mismatch", {}, ""
        elif focus.status == "open":
            return "open_focus", {}, ""
        elif focus.status == "blocked" and focus.blocker:
            fields["focus"] = asdict(focus)
            for key in ("created_at", "updated_at", "source_finished_at"):
                fields["focus"][key] = fields["focus"][key].isoformat()
            labels.append(f"blocked focus v{focus.version}")
        else:
            return "focus_uncertain", {}, ""
    if job.procedure_enabled:
        for state in ("active", "pending"):
            record = store.get_procedure(job.id, state)
            if record is not None:
                if record["definition_identity"] != definition:
                    return "procedure_definition_mismatch", {}, ""
                fields[state] = record
                labels.append(f"{state} PROC{record['version']}")
    return None, fields, ", ".join(labels)


class _HealthFailure(ValueError):
    """Only fixed diagnostic counter names may be shown to operators."""


def fingerprint(app, job, guidance_fields, ignore_vision_failures=False):
    """Snapshot declarations only. Never probe hardware, deliver or call a model."""
    state = app.runtime_state
    host = state.platform
    if host is None or not app.hardware.is_running or app._cognition_preparation_failed:
        raise ValueError("missing readiness evidence")
    if (app._platform_monitor.thermal_warning_active or app._platform_monitor.memory_pressure_active
            or ("battery_voltage" in app.hardware.capabilities and
                (state.power.condition is None or state.power.condition.value != "normal"
                 or state.power.battery_voltage_v is None))):
        raise ValueError("platform attention required")
    health = app._diagnostic_runtime_health()
    for name, value in health["observability"].items():
        if name == "vision_failures" and ignore_vision_failures:
            continue
        if value and name.endswith(("_failures", "_errors")):
            raise _HealthFailure(name)
    config = app._diagnostic_effective_config()
    # Exclude changing sample metadata, identifiers and resource counters.
    for key in ("observed_at", "run_id"):
        config.pop(key)
    definition = asdict(job)
    for key in ("created_at", "updated_at"):
        definition[key] = definition[key].isoformat()
    fields = {
        "version": 2, "job": definition, "runtime": config, "guidance": guidance_fields,
        "startup_prompt": app.options.startup_prompt,
        "platform": [host.hostname, host.system, host.release, host.model,
                     host.machine, host.python_version, host.memory_total_bytes,
                     host.memory_available_bytes is not None, host.cpu_temperature_celsius is not None],
        "capabilities": health["capabilities"],
        "hardware": [app.hardware.is_physical, sorted(app.hardware.capabilities)],
        "body": sorted(app.body_backend.capabilities) if app.body_backend else None,
        "vision_model": getattr(app._visual_perception_backend, "model", None),
        "routes": sorted(route.name for route in app._operator_delivery_routes.destinations),
        "power": state.power.condition,
    }
    return hashlib.sha256(json.dumps(fields, sort_keys=True, allow_nan=False).encode()).hexdigest()


def assess(app, job, latest, policy, now):
    """Shared read-only decision for trigger admission and the operator preview."""
    try:
        reason, fields, labels = guidance(app.jobs, job)
    except Exception:
        return Decision("guidance_unavailable")
    if reason:
        return Decision(reason)
    try:
        ignore = policy.get("ignore_vision_failures") == 1
        review = Review(policy["generation"], fingerprint(app, job, fields, ignore), ignore)
        if not policy["baseline_at"]:
            reason = "no_baseline"
        elif (latest is None or latest.id != policy["baseline_run"]
              or latest.status is not JobRunStatus.COMPLETED):
            reason = "intervening_run"
        elif review.fingerprint != policy["fingerprint"]:
            reason = "declarations_changed"
        else:
            age = now - datetime.fromisoformat(policy["baseline_at"])
            reason = "unchanged" if timedelta(0) <= age < timedelta(
                minutes=policy["minutes"]) else "review_due"
        return Decision(reason, review, labels)
    except _HealthFailure as error:
        return Decision("health_" + str(error), guidance=labels)
    except Exception:
        return Decision("readiness_uncertain", guidance=labels)


def preview(app, job, policy):
    try:
        trigger = app.jobs.get_trigger(job.id, JobTriggerType.RUNTIME_READY)
        if not job.enabled or not trigger or not trigger.enabled:
            return "Inactive (Job or runtime_ready trigger disabled)"
        runs = app.jobs.list_runs(job.id)
        decision = assess(app, job, runs[-1] if runs else None, policy,
                          app._aware_wall_clock().astimezone(UTC))
    except Exception:
        return "Full review (precheck unavailable)"
    action = "Skip" if decision.reason == "unchanged" else "Full review"
    detail = f", {decision.guidance}" if decision.guidance else ""
    return f"{action} ({decision.reason}{detail})"


def evaluate(app, job, latest):
    """Only a durably acknowledged skip can suppress an occurrence."""
    try:
        policy = app.jobs.get_precheck(job.id)
        if policy is None:
            return False, None
        now = app._aware_wall_clock().astimezone(UTC)
        decision = assess(app, job, latest, policy, now)
        reason = decision.reason
        skip = reason == "unchanged"
        app.jobs.note_precheck(job.id, policy["generation"], now, reason)
        LOG.info("[JOBS] trigger=runtime_ready job=JOB%s activation=%s reason=%s baseline_run=%s",
                 job.id, "skipped" if skip else "review", reason, policy["baseline_run"])
        return skip, None if skip else decision.review
    except Exception as error:
        LOG.warning("[JOBS] job=JOB%s precheck=unavailable fallback=review error=%s",
                    job.id, type(error).__name__)
        return False, None


def remember(app, binding, review):
    """A failed, interrupted, continued or changing review cannot seed a skip."""
    try:
        job = app.jobs.get_job(binding.job.id)
        run = app.jobs.get_run(binding.run.id)
        if job != binding.job or run.status is not JobRunStatus.COMPLETED:
            return
        reason, fields, _ = guidance(app.jobs, job)
        if reason is None and fingerprint(
                app, job, fields, review.ignore_vision_failures) == review.fingerprint:
            app.jobs.save_precheck(job.id, review.generation, run.id, review.fingerprint,
                                   app._aware_wall_clock().astimezone(UTC))
    except _HealthFailure as error:
        LOG.warning("[JOBS] job=JOB%s precheck=baseline_unavailable reason=health_%s",
                    binding.job.id, error)
    except Exception as error:
        LOG.warning("[JOBS] job=JOB%s precheck=baseline_unavailable error=%s",
                    binding.job.id, type(error).__name__)
