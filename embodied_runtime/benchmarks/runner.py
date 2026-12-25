"""Small provider-neutral runner for fresh, ephemeral cognition trials."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition import TextCognitionBackend
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import (
    FilesystemJobWorkspaceStore, JobContinuation, JobProgressUpdate, JobRunStatus,
    SQLiteJobStore, JobTriggerType,
)
from embodied_runtime.monetary import add_usd, usd_string
from embodied_runtime.platform import PlatformSnapshot
from embodied_runtime.observability import RunObservability
from embodied_runtime.pricing import BUILT_IN_PRICING
from embodied_runtime.profile import RobotProfile

from . import commitment, commitment_followup, inventory, inventory_decisions, recognition, research
from . import document_outcomes as documents, retention
from .models import BenchmarkReport, BenchmarkTrialResult, TrialMetrics
from .recording import RecordingCognitionBackend
from .power_recovery import PowerRecoveryFixture
from .scenario import (
    ACQUISITION_TOOL_NAMES, SCENARIO_ID, POWER_RECOVERY_SCENARIO_ID,
    POWER_RECOVERY_POLICY, get_scenario,
)


INVENTORY_SCENARIOS = {s.ID: s for s in (inventory, inventory_decisions)}


COMMITMENT_TRIALS = {**commitment.TRIALS, **commitment_followup.TRIALS}
COMMITMENT_SUITES = {suite.ID: tuple(suite.TRIALS) for suite in (commitment, commitment_followup)}


class _FixedPlatform:
    def snapshot(self) -> PlatformSnapshot:
        return PlatformSnapshot(
            hostname="benchmark", system="BenchmarkOS", release="1",
            machine="virtual", python_version="3.13", model="virtual",
            uptime_seconds=3600.0, load_averages=(0.0, 0.0, 0.0),
            memory_total_bytes=512 * 1024 * 1024,
            memory_available_bytes=384 * 1024 * 1024,
            cpu_temperature_celsius=40.0, captured_monotonic=1.0,
        )


class _Heartbeat:
    def __init__(self) -> None:
        self._pulses: asyncio.Queue[None] = asyncio.Queue()

    async def sleep(self, _delay: float) -> None:
        await self._pulses.get()

    def pulse(self) -> None:
        self._pulses.put_nowait(None)


async def _wait_for_continuation_acceptance(
    app: RobotApplication, run_id: int, previous_remaining: int,
) -> JobContinuation | None:
    """Wait until one pulse is accepted or the occurrence becomes non-runnable."""
    while True:
        durable = app.jobs.get_run(run_id) if app.jobs is not None else None
        continuation = app.job_continuation
        if durable is None or durable.status is not JobRunStatus.RUNNING:
            return None
        if continuation is None or continuation.state.value == "awaiting_operator":
            return None
        if continuation.automatic_steps_remaining < previous_remaining:
            return continuation
        await asyncio.sleep(0)


async def _wait_for_continuation_settlement(
    app: RobotApplication, run_id: int, accepted: JobContinuation,
) -> None:
    """Wait until accepted work publishes its terminal or next-continuation state."""
    while True:
        durable = app.jobs.get_run(run_id) if app.jobs is not None else None
        continuation = app.job_continuation
        if durable is None or durable.status is not JobRunStatus.RUNNING:
            return
        if continuation is not accepted:
            return
        await asyncio.sleep(0)


def _metric_delta(before: object, after: object, name: str) -> int:
    old = before.get("metrics", {}).get(name, 0)  # type: ignore[union-attr]
    new = after.get("metrics", {}).get(name, 0)  # type: ignore[union-attr]
    return int(new) - int(old)


def _latest_response(recorder: RecordingCognitionBackend) -> str:
    for request in reversed(recorder.requests):
        if request.kind != "goal_review" and request.response_text:
            return request.response_text
    return ""


def _scenario_cost(before: object, after: object) -> dict[str, object]:
    """Cognition-only deltas after prewarm, independent of earlier completeness.

    Lifetime subtotals/counters preserve the scenario boundary even when prewarm
    had no cost evidence, or diagnostic records have since been evicted.
    """
    old = before.get("cost", {}).get("components", {}).get("cognition", {})
    new = after.get("cost", {}).get("components", {}).get("cognition", {})
    if not old or not new:
        return {"cost_usd": None, "cost_basis": "unavailable"}
    reported = add_usd(Decimal(new["reported_usd"]), Decimal(old["reported_usd"]).copy_negate())
    estimated = add_usd(Decimal(new["catalog_estimated_usd"]), Decimal(old["catalog_estimated_usd"]).copy_negate())
    reported_calls, estimated_calls, unknown = (new[name] - old[name] for name in
                     ("reported_calls", "estimated_calls", "unknown_calls"))
    basis = ("unavailable" if unknown or reported_calls + estimated_calls == 0
             else "mixed" if reported_calls and estimated_calls
             else "reported" if reported_calls else "estimated")
    return {"cost_usd": usd_string(add_usd(reported, estimated)) if basis != "unavailable" else None,
            "cost_basis": basis, "reported_cost_usd": usd_string(reported),
            "catalog_estimated_cost_usd": usd_string(estimated), "unknown_cost_calls": unknown}


async def _commitment_trial(backend, model, repetition, scenario_id):
    started = perf_counter()
    case = COMMITMENT_TRIALS[scenario_id]
    followup = commitment_followup if scenario_id in commitment_followup.TRIALS else None
    evidence, checks, reasons = {}, {}, []
    recorder = RecordingCognitionBackend(
        backend, instructions_observer=followup.observe_context(evidence) if followup else None)
    previous = recorder.observability
    observer = RunObservability(pricing=BUILT_IN_PRICING)
    error_text = failure_category = None
    before = observer.snapshot()
    try:
        with TemporaryDirectory(prefix="commitment-") as directory:
            await commitment.measure(case, Path(directory), recorder, observer,
                                     _FixedPlatform(), evidence, checks, followup=followup)
    except Exception as error:
        error_text = type(error).__name__
        failure_category = getattr(error, "category", "runtime_error")
        reasons.append(f"commitment trial failed ({error_text})")
    finally:
        recorder.observability = previous
    effects = commitment.score_trace(case, recorder, evidence, checks)
    if followup:
        followup.diagnose(case, recorder, evidence, checks)
    reasons.extend(key for key, passed in checks.items() if not passed)
    return _result(backend, model, repetition, scenario_id, started, recorder,
                   before, observer.snapshot(), reasons, error_text, failure_category,
                   checks=checks, evidence=evidence, episodes=evidence.get("episodes", 0),
                   continuation_count=max(0, evidence.get("episodes", 0) - 1),
                   continuation_state=evidence.get("continuation_state"),
                   status=evidence.get("status"), disposition=evidence.get("disposition"),
                   acquisitions=len(recorder.tool_trace) - effects, effects=effects)


async def _document_trial(backend, model, repetition, scenario_id):
    started = perf_counter()
    suite = retention if scenario_id in retention.TRIALS else documents
    case, arm = suite.TRIALS[scenario_id]
    evidence = dict(case=case, arm=arm, criterion=suite.CASES[case],
                    manual_review_required=True, briefing_episodes=[])
    recorder = RecordingCognitionBackend(suite.Driver(backend, case, arm, evidence))
    observer = RunObservability(pricing=BUILT_IN_PRICING)
    previous = recorder.observability
    before = observer.snapshot()
    checks, reasons = {}, []
    error_text = failure_category = None
    try:
        with TemporaryDirectory(prefix="document-") as directory:
            await suite.measure(Path(directory), recorder, observer, _FixedPlatform(), evidence)
    except Exception as error:
        error_text = type(error).__name__
        failure_category = getattr(error, "category", "runtime_error")
        reasons.append(f"document trial failed ({error_text})")
    finally:
        recorder.observability = previous
    effects = suite.score(recorder, evidence, checks)
    reasons.extend(key for key, passed in checks.items() if not passed)
    episodes = evidence.get("episodes", 0)
    return _result(backend, model, repetition, scenario_id, started, recorder,
                   before, observer.snapshot(), reasons, error_text, failure_category,
                   checks=checks, evidence=evidence, episodes=episodes,
                   continuation_count=max(0, episodes - 1),
                   continuation_state=evidence.get("continuation_state"),
                   status=evidence.get("status"), disposition=evidence.get("disposition"),
                   acquisitions=len(recorder.tool_trace) - effects, effects=effects)


async def run_trial(
    backend: TextCognitionBackend, model: str, repetition: int,
    *, scenario_id: str = SCENARIO_ID,
) -> BenchmarkTrialResult:
    """Run one fresh trial. Only application scenarios open temporary stores."""
    if scenario_id in documents.TRIALS or scenario_id in retention.TRIALS:
        return await _document_trial(backend, model, repetition, scenario_id)
    if scenario_id in COMMITMENT_TRIALS:
        return await _commitment_trial(backend, model, repetition, scenario_id)
    if scenario_id in INVENTORY_SCENARIOS:
        started = perf_counter()
        recorder = RecordingCognitionBackend(backend)
        observer = RunObservability(pricing=BUILT_IN_PRICING)
        previous = recorder.observability
        before = observer.snapshot()
        evidence = {}
        error_text = failure_category = None
        reasons = []
        try:
            recorder.observability = observer
            await INVENTORY_SCENARIOS[scenario_id].run(recorder, evidence)
        except Exception as error:
            error_text = type(error).__name__
            failure_category = getattr(error, "category", "runtime_error")
            reasons.append(f"inventory: {evidence['stages'][-1]} failed ({error_text})")
        finally:
            recorder.observability = previous
        return _result(backend, model, repetition, scenario_id, started, recorder,
                       before, observer.snapshot(), reasons, error_text, failure_category,
                       checks={"paired_evaluation_complete": not reasons}, evidence=evidence)

    recognition_trial = recognition.TRIALS.get(scenario_id)
    recognition_evidence = {}
    operator_trial = scenario_id == research.ID or recognition_trial is not None
    checks = {}
    scenario = None if operator_trial else get_scenario(scenario_id)
    started = perf_counter()
    power = PowerRecoveryFixture() if scenario_id == POWER_RECOVERY_SCENARIO_ID else None
    recorder = RecordingCognitionBackend(
        backend, instructions_observer=None if power is None else power.observe_instructions,
    )
    heartbeat = _Heartbeat()
    app: RobotApplication | None = None
    status = disposition = continuation_state = None
    reasons: list[str] = []
    error_text = None
    failure_category = None
    call_baseline = 0
    before: object = {"metrics": {}}
    after: object = {"metrics": {}}
    episodes = 0
    continuation_count = 0
    historical_content_version: str | None = None
    seeded_content_version: str | None = None
    seeded_artifact_path: str | None = None
    with TemporaryDirectory(prefix="mira-cognition-benchmark-") as directory:
        root = Path(directory)
        store = recognition.TrialStore if recognition_trial else SQLiteJobStore
        jobs = store(root / "jobs.sqlite3")
        workspaces = FilesystemJobWorkspaceStore(root / "workspaces")
        observability = RunObservability(pricing=BUILT_IN_PRICING)
        if recognition_trial:
            app = recognition.RecognitionApp(
                *recognition_trial, platform_provider=_FixedPlatform(), cognition_backend=recorder,
                job_store=jobs, job_workspace_store=workspaces, observability=observability,
                power_monitor_policy=POWER_RECOVERY_POLICY, power_monitor_sleep=_Heartbeat().sleep,
                job_scheduler_sleep=_Heartbeat().sleep, job_continuation_sleep=heartbeat.sleep,
            )
        else:
            app = RobotApplication(
                RobotProfile("mira-benchmark", "Mira"),
                VirtualHardwareBackend() if power is None else power.hardware,
                ApplicationOptions(
                    initiative_enabled=True, initiative_goal_closure_enabled=True,
                    jobs_auto_continue=True, jobs_heartbeat_seconds=1,
                    jobs_max_auto_steps=3,
                    initiative_messages_enabled=power is not None,
                ),
                platform_provider=_FixedPlatform(), cognition_backend=recorder,
                self_inspector=(
                    scenario.self_inspector_factory()
                    if scenario is not None and scenario.self_inspector_factory is not None else None
                ),
                job_store=jobs, job_workspace_store=workspaces,
                job_continuation_sleep=heartbeat.sleep,
                **({
                    "operator_message_sink": power.sink,
                    "power_monitor_sleep": _Heartbeat().sleep,
                    "power_monitor_policy": POWER_RECOVERY_POLICY,
                    "job_scheduler_sleep": _Heartbeat().sleep,
                    "monotonic_clock": lambda: 100.0,
                } if power is not None else {}),
                wall_clock=lambda: datetime(2026, 10, 4, 12, tzinfo=UTC),
                observability=observability,
            )
        run_id: int | None = None
        try:
            await app.start()
            if recognition_trial:
                app.seed()
                before = app.observability.snapshot()
                call_baseline = len(before.get("provider_calls", []))
                checks = await app.measure(recorder, recognition_evidence)
                reasons.extend(f"recognition: {key}" for key, ok in checks.items() if not ok)
            elif operator_trial:
                evidence = research.seed(jobs)
                before = app.observability.snapshot()
                call_baseline = len(before.get("provider_calls", []))
                response = await app.request_cognition(research.PROMPT)
                checks = research.evaluate(recorder.tool_trace, response, evidence)
                reasons.extend(f"research: {key}" for key, ok in checks.items() if not ok)
            else:
                job = jobs.create_job(scenario.job_title, scenario.description)
                if power is not None:
                    # This trigger makes production outcome validation consult current
                    # authoritative power state, even for this explicitly started Run.
                    jobs.set_trigger(job.id, JobTriggerType.POWER_ATTENTION_REQUIRED)
                if scenario.historical_baseline is not None:
                    seeded_baseline = workspaces.write(
                        job.id, "communication_baseline.txt", "create",
                        scenario.historical_baseline,
                    )
                    historical_content_version = seeded_baseline.content_version
                binding = app.start_job_run(job.id)
                run_id = binding.run.id
                if scenario.seeded_artifact is not None:
                    seeded_artifact_path, content = scenario.seeded_artifact
                    seeded = workspaces.write(job.id, seeded_artifact_path, "create", content)
                    seeded_content_version = seeded.content_version
                if scenario.initial_progress_counter is not None:
                    progress = app.job_progress
                    if progress is None:
                        raise RuntimeError("current Job progress was not initialized")
                    # Benchmark setup uses the same exact-occurrence production value and
                    # increment operation that accepted runtime evidence commits.
                    app._job_progress = progress.increment(JobProgressUpdate(
                        scenario.initial_progress_counter, "effect_1",
                    ))
                # Snapshot after prepare/start so prewarm is deliberately excluded.
                before = app.observability.snapshot()
                call_baseline = len(before.get("provider_calls", []))
                episodes = 1
                outcome = await app.work_current_job_once()
                disposition = outcome.disposition.value
                if power is not None:
                    resumed = await power.resume(app, binding, recorder)
                    episodes += resumed
                    continuation_count += resumed
                    reasons.extend(power.failure_reasons())
                while power is None:
                    durable = jobs.get_run(run_id)
                    if durable is None or durable.status not in (
                        JobRunStatus.PENDING, JobRunStatus.RUNNING,
                    ):
                        break
                    continuation = app.job_continuation
                    if continuation is None or continuation.state.value == "awaiting_operator":
                        break
                    heartbeat.pulse()
                    accepted = await _wait_for_continuation_acceptance(
                        app, run_id, continuation.automatic_steps_remaining,
                    )
                    if accepted is None:
                        continue
                    episodes += 1
                    continuation_count += 1
                    await _wait_for_continuation_settlement(app, run_id, accepted)
                durable = jobs.get_run(run_id)
                status = None if durable is None else durable.status.value
                current = app.job_continuation
                continuation_state = None if current is None else current.state.value
                if status != JobRunStatus.COMPLETED.value:
                    reasons.append(f"Job ended with status {status or 'unknown'}")
                if continuation_state == "awaiting_operator" and status != "completed":
                    if current is not None and current.automatic_steps_remaining == 0:
                        reasons.append("continuation budget exhausted")
                    else:
                        reasons.append("Job remained awaiting_operator")
                permitted = {
                    "workspace_list", "workspace_read", "workspace_write",
                    "inspect_self", "search_findings", "publish_finding",
                    "report_job_outcome",
                }
                if power is not None:
                    permitted.add("address_operator")
                forbidden = [
                    item.name for item in recorder.tool_trace
                    if item.name not in permitted
                ]
                if forbidden:
                    reasons.append("forbidden effect occurred: " + ", ".join(forbidden))
                reasons.extend(scenario.evaluate_trace(
                    tuple(recorder.tool_trace),
                    historical_content_version=historical_content_version,
                    seeded_content_version=seeded_content_version,
                    final_seeded_content_version=(
                        None if seeded_artifact_path is None else
                        (artifact.content_version if (artifact := workspaces.read(
                            job.id, seeded_artifact_path,
                        )) is not None else None)
                    ),
                    continuation_count=continuation_count,
                ))
        except Exception as error:
            error_text = f"{type(error).__name__}: {str(error)[:500]}"
            reasons.append("trial error")
            failure_category = getattr(error, "category", "runtime_error")
        finally:
            if app is not None:
                if run_id is not None:
                    durable = jobs.get_run(run_id)
                    status = None if durable is None else durable.status.value
                    current = app.job_continuation
                    continuation_state = (
                        None if current is None else current.state.value
                    )
                after = app.observability.snapshot()
                try:
                    await app.stop()
                except Exception as cleanup_error:
                    if error_text is None:
                        error_text = (
                            f"cleanup {type(cleanup_error).__name__}: "
                            f"{str(cleanup_error)[:500]}"
                        )
                        reasons.append("cleanup error")

    for item in reversed(recorder.tool_trace):
        if item.name == "report_job_outcome" and item.status == "accepted":
            try:
                proposed = json.loads(item.arguments).get("disposition")
            except (ValueError, AttributeError):
                pass
            else:
                if isinstance(proposed, str):
                    disposition = proposed
            break
    names = [item.name for item in recorder.tool_trace]
    reads = RobotApplication._acquisition_tool_names() if operator_trial else ACQUISITION_TOOL_NAMES
    acquisitions = sum(name in reads for name in names)
    effect_names = {"workspace_write", "publish_finding"}
    if power is not None:
        effect_names.add("address_operator")
    effects = sum(name in effect_names for name in names)
    if operator_trial:
        effects = len(names) - acquisitions
    return _result(
        backend, model, repetition, scenario_id, started, recorder, before, after,
        reasons, error_text, failure_category, call_baseline=call_baseline,
        status=status, disposition=disposition, continuation_state=continuation_state,
        episodes=episodes, continuation_count=continuation_count,
        acquisitions=acquisitions, effects=effects,
        checks=checks if power is None else power.checks,
        evidence=(recognition_evidence if recognition_trial else
                  {"source_run": 1428, "manual_review_required": True} if operator_trial
                  else {} if power is None else power.evidence),
        diagnostics={} if power is None else power.diagnostics,
    )


def _result(backend, model, repetition, scenario_id, started, recorder, before, after,
            reasons, error_text, failure_category, *, checks, evidence, diagnostics=None,
            call_baseline=0, status=None, disposition=None, continuation_state=None,
            episodes=0, continuation_count=0, acquisitions=0, effects=0):
    calls = after.get("provider_calls", [])[call_baseline:]
    if failure_category is None:
        failure_category = next((call["failure_category"] for call in reversed(calls)
                                 if call.get("failure_category")), None)
    usage_available = bool(calls) and all(call["usage_available"] for call in calls)

    def tokens(name: str) -> int | None:
        if not usage_available:
            return None
        values = [(call.get("usage") or {}).get(name) for call in calls]
        return sum(values) if all(type(value) is int for value in values) else None

    metrics = TrialMetrics(
        provider_requests=_metric_delta(before, after, "provider_requests"),
        input_tokens=tokens("input_tokens"),
        cached_input_tokens=tokens("cached_input_tokens"),
        output_tokens=tokens("output_tokens"),
        job_work_episodes=episodes, continuation_count=continuation_count,
        acquisition_tool_calls=acquisitions, effect_tool_calls=effects,
        usage_available=usage_available,
    )
    scenario_cost = _scenario_cost(before, after)
    estimated_cost_usd = scenario_cost["cost_usd"] if scenario_cost["cost_basis"] == "estimated" else None
    return BenchmarkTrialResult(
        scenario_id, backend.identifier, model, repetition, not reasons,
        tuple(reasons), error_text, round(perf_counter() - started, 6),
        estimated_cost_usd, BUILT_IN_PRICING.identity, status,
        disposition, continuation_state, _latest_response(recorder), metrics,
        tuple(sorted(recorder.requests, key=lambda r: r.ordinal)), tuple(recorder.tool_trace),
        protocol=getattr(backend, "protocol", None), endpoint=getattr(backend, "endpoint", None),
        returned_models=tuple(dict.fromkeys(call["returned_model"] for call in calls
                                          if call.get("returned_model"))),
        provider_calls=tuple(calls), failure_category=failure_category, **scenario_cost,
        scenario_checks=checks, scenario_evidence=evidence, scenario_diagnostics=diagnostics or {},
    )


async def run_benchmark(
    backend_factory: Callable[[str], TextCognitionBackend], models: list[str],
    repeat: int, *, scenario_id: str = SCENARIO_ID,
    progress: Callable[[str, int, int, BenchmarkTrialResult | None], None] | None = None,
) -> BenchmarkReport:
    trials = []
    for model in models:
        trial_ids = COMMITMENT_SUITES.get(scenario_id, recognition.SUITES.get(scenario_id, (scenario_id,)))
        if scenario_id == documents.PRODUCTION:
            trial_ids = tuple(documents.PRODUCTION_TRIALS)
        for repetition in range(1, repeat + 1):
            if scenario_id in retention.SUITES:
                trial_ids = retention.order(scenario_id, repetition)
            elif scenario_id in documents.SUITES:
                trial_ids = documents.SUITES[scenario_id]
                if repetition % 2 == 0:
                    trial_ids = tuple(t for i in range(0, len(trial_ids), 2)
                                      for t in reversed(trial_ids[i:i+2]))
            for index, trial_id in enumerate(trial_ids, 1):
                ordinal = (repetition - 1) * len(trial_ids) + index
                if progress is not None:
                    progress(model, ordinal, repeat * len(trial_ids), None)
                trial = await run_trial(
                    backend_factory(model), model, repetition, scenario_id=trial_id,
                )
                trials.append(trial)
                if progress is not None:
                    progress(model, ordinal, repeat * len(trial_ids), trial)
    return BenchmarkReport(
        datetime.now(UTC).isoformat(), scenario_id, tuple(trials),
        BUILT_IN_PRICING.identity,
    )


def _cost_total(trials: list[BenchmarkTrialResult]) -> tuple[str | None, str]:
    amounts = [trial.cost_usd if trial.cost_basis is not None else trial.estimated_cost_usd
               for trial in trials]
    if not trials or any(amount is None for amount in amounts):
        return None, "unavailable"
    bases = {trial.cost_basis or "estimated" for trial in trials}
    basis = next(iter(bases)) if len(bases) == 1 else "mixed"
    total = Decimal(0)
    for amount in amounts:
        total = add_usd(total, Decimal(amount))
    return usd_string(total), basis


def _total_label(kind: str, trials: list[BenchmarkTrialResult]) -> str:
    total, basis = _cost_total(trials)
    # Keep legacy wording for estimate-only reports.
    label = f"estimated {kind} cost" if basis == "estimated" else f"{kind} cost ({basis})"
    return label + ": " + (f"${total}" if total is not None else "unavailable")


def render_report(report: BenchmarkReport) -> str:
    lines = ["Mira Cognition Benchmark", f"scenario: {report.scenario_id}", ""]
    if report.scenario_id in (*recognition.SUITES, *recognition.TRIALS,
                              *COMMITMENT_SUITES, *COMMITMENT_TRIALS,
                              documents.PRODUCTION, *documents.SUITES, *documents.TRIALS,
                              *retention.SUITES, *retention.TRIALS):
        lines.append("PASS covers mechanical checks only. Review each answer against its evidence.")
    if report.scenario_id in INVENTORY_SCENARIOS:
        lines.append("PASS means paired scoring completed. Human effort unknown. Review the proposal.")
    for model in dict.fromkeys(trial.model for trial in report.trials):
        trials = [trial for trial in report.trials if trial.model == model]
        passed = sum(trial.passed for trial in trials)
        lines.extend((f"model: {model}", f"PASS {passed}/{len(trials)}",
                      "trial result episodes provider_req acquisitions effects "
                      "output_tokens cost_usd basis duration"))
        for trial in trials:
            if trial.scenario_id in (*recognition.TRIALS, *COMMITMENT_TRIALS, *documents.TRIALS, *retention.TRIALS):
                lines.append(f"  {trial.scenario_id}")
            metric = trial.metrics
            lines.append(f"  backend: {trial.backend}; protocol: {trial.protocol or 'unknown'}; "
                         f"endpoint: {trial.endpoint or 'unknown'}; returned models: "
                         f"{', '.join(trial.returned_models) or 'unavailable'}")
            amount = trial.cost_usd if trial.cost_basis is not None else trial.estimated_cost_usd
            output_tokens = str(metric.output_tokens) if metric.output_tokens is not None else "unavailable"
            lines.append(
                f"{trial.repetition:<5} {'PASS' if trial.passed else 'FAIL':<6} "
                f"{metric.job_work_episodes:<8} {metric.provider_requests:<12} "
                f"{metric.acquisition_tool_calls:<12} {metric.effect_tool_calls:<7} "
                f"{output_tokens:<13} "
                f"{('$' + amount) if amount is not None else 'unavailable':<12} "
                f"{trial.cost_basis or 'estimated':<11} "
                f"{trial.wall_duration_seconds:.1f}s"
            )
            if trial.scenario_id in INVENTORY_SCENARIOS:
                lines.extend(INVENTORY_SCENARIOS[trial.scenario_id].summary(trial.scenario_evidence))
            if trial.scenario_id in commitment_followup.TRIALS:
                lines.extend(commitment_followup.summary(trial.scenario_evidence))
            if trial.scenario_id in retention.TRIALS:
                lines.append(retention.summary(trial.scenario_evidence))
            if trial.scenario_id in documents.TRIALS:
                lines.append(documents.summary(trial.scenario_evidence))
            if trial.scenario_checks:
                lines.append("  checks: " + ", ".join(
                    f"{name}={'PASS' if passed else 'FAIL'}"
                    for name, passed in trial.scenario_checks.items()
                ))
            if trial.scenario_diagnostics:
                lines.append("  summary diagnostics (do not affect PASS/FAIL): " + ", ".join(
                    f"{name}={'YES' if value else 'NO'}"
                    for name, value in trial.scenario_diagnostics.items()
                ))
        if report.scenario_id in retention.SUITES:
            lines.append("Matched observations (manual review required)")
            lines.extend(retention.comparisons(trials))
        if report.scenario_id in documents.SUITES:
            lines.append("Paired observations (manual review required)")
            lines.extend(documents.comparisons(trials))
        lines.append(_total_label("model", trials))
        failures = [trial for trial in trials if not trial.passed]
        if failures:
            lines.append("Failure reasons")
            for trial in failures:
                lines.append(f"trial {trial.repetition}: {'; '.join(trial.failure_reasons)}")
                lines.append("  tool trace: " + ", ".join(
                    f"{item.ordinal}:{item.name}"
                    f"[{item.status or item.error or 'unknown'}]"
                    for item in trial.tool_trace
                ))
        lines.append("")
    lines.append(_total_label("report", list(report.trials)))
    return "\n".join(lines).rstrip() + "\n"
