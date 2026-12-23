import json
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from embodied_runtime.app import (
    INSPECT_JOB_RESULT_TOOL, ApplicationOptions, RobotApplication,
)
from embodied_runtime.cognition import CognitionToolCall, TextCognitionBackend
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobRunStatus, JobTriggerType, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_platform import snapshot


class Platform:
    def snapshot(self):
        return snapshot()


class ScriptedBackend(TextCognitionBackend):
    identifier = "job-result-test"

    def __init__(self, calls=(), final="The previous JobRun reported its findings."):
        self.calls = list(calls)
        self.final = final
        self.requests = []
        self.results = []

    async def respond(self, message, *, instructions=None, tools=(),
                      tool_executor=None, refreshed_instructions=None):
        self.requests.append((instructions, tuple(tool.name for tool in tools)))
        if self.calls:
            name, arguments = self.calls.pop(0)
            result = await tool_executor(CognitionToolCall(name, json.dumps(arguments)))
            self.results.append(json.loads(result.output))
            return "acquiring"
        return self.final


class JobResultRetrievalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "jobs.sqlite3"
        self.store = SQLiteJobStore(self.path)

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        self.temp.cleanup()

    def app(self, backend=None, *, store=True, initiative=False):
        return RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=initiative),
            platform_provider=Platform(), cognition_backend=backend or ScriptedBackend(),
            job_store=self.store if store else None,
            wall_clock=lambda: datetime(2026, 9, 26, 12, tzinfo=UTC),
        )

    def terminal(self, job_id, status, summary=None, report=None):
        run = self.store.create_run(job_id)
        if status is not JobRunStatus.STOPPED:
            self.store.transition_run(run.id, JobRunStatus.RUNNING)
        return self.store.transition_run(
            run.id, status,
            outcome_summary=summary if status is JobRunStatus.COMPLETED else None,
            error_summary=summary if status is JobRunStatus.FAILED else None,
            result_report=report,
        )

    async def inspect(self, selector):
        app = self.app()
        await app.start()
        result = app._execute_job_result_inspection(CognitionToolCall(
            INSPECT_JOB_RESULT_TOOL.name, json.dumps({"selector": selector})
        ))
        return json.loads(result.output)

    async def test_five_completed_results_in_one_operator_acquisition(self):
        backend = ScriptedBackend([("inspect_recent_job_results", {"job_id": 4, "limit": 5})])
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)
        for i in range(3):
            other = self.store.create_job(f"other {i}")
        job = self.store.create_job("Nightly review")
        runs = [self.terminal(job.id, JobRunStatus.COMPLETED, f"summary {i}",
                              "a" * 1190 + f"end {i}") for i in range(6)]
        self.terminal(other.id, JobRunStatus.COMPLETED, "wrong job")
        self.terminal(job.id, JobRunStatus.FAILED, "failed")
        self.terminal(job.id, JobRunStatus.STOPPED)
        self.store.create_run(job.id)
        with patch.object(self.store, "list_runs", side_effect=AssertionError):
            await app.request_cognition("Compare my last five JOB4 results")
        self.assertIn("inspect_recent_job_results", backend.requests[0][1])
        result, = backend.results
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["content_authority"], "historical_non_authoritative")
        coverage = result["coverage"]
        self.assertEqual((coverage["requested"], coverage["returned"]), (5, 5))
        self.assertTrue(coverage["has_more"])
        self.assertIn("manual", coverage["activation"])
        self.assertEqual([item["run_id"] for item in result["results"]],
                         [f"RUN{run.id}" for run in runs[:0:-1]])
        for item, run in zip(result["results"], runs[:0:-1], strict=True):
            self.assertEqual(item["finished_at"], run.finished_at.isoformat())
            self.assertEqual(item["summary"], run.outcome_summary)
            self.assertEqual(item["report"], run.result_report)
            self.assertFalse(item["report_truncated"])
            self.assertIn(run.result_report, backend.requests[1][0])
        self.assertIn("acquisitions_remaining: 1", backend.requests[1][0])

    async def test_recent_results_partial_empty_missing_and_shortened(self):
        backend = ScriptedBackend()
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)

        def read(job_id, limit=5):
            return json.loads(app._execute_recent_job_results(CognitionToolCall(
                "inspect_recent_job_results", json.dumps(dict(job_id=job_id, limit=limit))
            )).output)

        self.assertEqual(read(1)["status"], "not_found")
        job = self.store.create_job("Small sample")
        self.assertEqual(read(job.id)["coverage"]["returned"], 0)
        self.terminal(job.id, JobRunStatus.COMPLETED, "legacy")
        self.terminal(job.id, JobRunStatus.COMPLETED, "s" * 501, "r" * 1201)
        result = read(job.id)
        self.assertEqual(result["coverage"]["returned"], 2)
        self.assertFalse(result["coverage"]["has_more"])
        newest, legacy = result["results"]
        self.assertIsNone(legacy["report"])
        self.assertFalse(legacy["report_truncated"])
        for key, size in (("summary", 500), ("report", 1200)):
            self.assertEqual(len(newest[key]), size)
            self.assertTrue(newest[key + "_truncated"])
            self.assertEqual(newest[key + "_chars"], size + 1)
        self.assertEqual(read(job.id, 1)["results"], [newest])
        with patch.object(self.store, "recent_completed_runs", side_effect=sqlite3.Error("secret")):
            self.assertEqual(read(job.id), {"status": "unavailable", "reason": "job_results_unavailable"})

    async def test_recent_results_validation_and_budget(self):
        args = {"job_id": 1, "limit": 5}
        backend = ScriptedBackend([("inspect_recent_job_results", args)] * 2)
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)
        job = self.store.create_job("A")
        self.terminal(job.id, JobRunStatus.COMPLETED, "done")
        for invalid in ({}, {"job_id": 1}, args | {"extra": 0},
                        *(args | {"limit": n} for n in (True, 0, -1, 6, 1.5, None)),
                        *(args | {"job_id": n} for n in (False, "JOB1", 0, 2**63))):
            output = app._execute_recent_job_results(CognitionToolCall(
                "inspect_recent_job_results", json.dumps(invalid)))
            self.assertEqual(json.loads(output.output)["status"], "rejected")
        with patch.object(self.store, "recent_completed_runs",
                          wraps=self.store.recent_completed_runs) as lookup:
            await app.request_cognition("Compare twice")
            lookup.assert_called_once_with(1, 5)
        self.assertEqual(backend.results[0], backend.results[1])
        self.assertIn("acquisitions_remaining: 1", backend.requests[2][0])

    async def test_idle_operator_can_check_standing_work_then_exact_definition(self):
        backend = ScriptedBackend([
            ("inspect_job_catalog", {"job_id": None, "after_job_id": None}),
            ("inspect_job_catalog", {"job_id": 1, "after_job_id": None}),
        ])
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)
        # Keep the catalog live without racing the scheduler during this question.
        await app.scheduled_job_controller.stop()
        job = self.store.create_job("Tend to my capabilities", "a" * 180 + " check health")
        self.store.set_trigger(job.id, JobTriggerType.RUNTIME_READY)
        self.store.set_trigger(job.id, JobTriggerType.THERMAL_WARNING_RAISED)
        self.store.set_trigger(job.id, JobTriggerType.MEMORY_PRESSURE_RAISED, enabled=False)
        self.store.set_schedule(job.id, None, "America/Toronto", cadence="hourly", minute=45)
        latest = self.terminal(job.id, JobRunStatus.FAILED, "private error report")
        disabled = self.store.create_job("Paused", enabled=False)
        self.store.set_schedule(disabled.id, "08:00", "UTC")
        self.store.set_trigger(disabled.id, JobTriggerType.RUNTIME_READY)
        self.assertEqual(app._diagnostic_job_runtime()["status"], "idle")
        with patch.object(self.store, "catalog_summary", wraps=self.store.catalog_summary) as summary:
            await app.request_cognition("Do I need another recurring health check?")
            summary.assert_called_once()
        initial, tools = backend.requests[0]
        self.assertIn("2 configured, 1 enabled", initial)
        self.assertIn("schedules: 1", initial)
        self.assertIn("triggers: 1", initial)
        self.assertIn("Tend to my capabilities", initial)
        self.assertNotIn("aaaaa", initial)
        self.assertIn("inspect_job_catalog", tools)
        self.assertNotIn("inspect_job_catalog", backend.requests[-1][1])
        self.assertNotIn("private error report", str(backend.results))
        page, exact = backend.results
        self.assertIsNone(page["next_after_job_id"])
        first, second = page["jobs"]
        self.assertFalse(second["enabled"])
        self.assertTrue(second["schedule"]["enabled"])
        self.assertEqual(first["latest_run"], {"run": f"RUN{latest.id}", "status": "failed"})
        self.assertEqual(first["schedule"], dict(cadence="hourly", minute=45, local_time=None,
                                                enabled=True, timezone="America/Toronto"))
        self.assertFalse(first["triggers"]["memory_pressure_raised"])
        self.assertTrue(first["description_truncated"])
        self.assertEqual(exact["jobs"][0]["description"], job.description)
        self.assertIn("check health", backend.requests[-1][0])
        self.assertEqual(len(self.store.list_runs(job.id)), 1)

    async def test_catalog_paging_and_summary_refresh(self):
        backend = ScriptedBackend()
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)
        await app.request_cognition("What responsibilities do you have?")
        self.assertIn("0 configured", backend.requests[0][0])
        for i in range(20):
            self.store.create_job(f"Responsibility {i}")
        self.store.set_schedule(2, "10:15", "UTC", enabled=False)
        backend.calls.extend([
            ("inspect_job_catalog", {"job_id": None, "after_job_id": None}),
            ("inspect_job_catalog", {"job_id": None, "after_job_id": 12}),
        ])
        await app.request_cognition("List my Jobs")
        initial = backend.requests[1][0]
        self.assertIn("6 of 20", initial)
        self.assertNotIn("Responsibility 6", initial)
        self.assertIn("schedules: 0", initial)
        self.assertEqual([r["next_after_job_id"] for r in backend.results], [12, None])
        self.assertEqual([j["job"] for r in backend.results for j in r["jobs"]],
                         [f"JOB{i}" for i in range(1, 21)])
        self.assertFalse(backend.results[0]["jobs"][1]["schedule"]["enabled"])

    async def test_catalog_disabled_and_autonomy_boundaries(self):
        backend = ScriptedBackend()
        disabled = self.app(backend, store=False)
        await disabled.start()
        self.addAsyncCleanup(disabled.stop)
        await disabled.request_cognition("What recurring work is configured?")
        self.assertNotIn("Standing Jobs", backend.requests[0][0])
        self.assertNotIn("inspect_job_catalog", backend.requests[0][1])
        self.assertNotIn("inspect_recent_job_results", backend.requests[0][1])
        app = self.app(initiative=True)
        await app.start()
        self.addAsyncCleanup(app.stop)
        app.set_goal("Check autonomous projections")
        for job_work in (False, True):
            self.assertNotIn("inspect_recent_job_results", [tool.name for tool in
                             app._initiative_tools_for_episode(job_work=job_work)])
            self.assertNotIn("inspect_job_catalog", [tool.name for tool in
                             app._initiative_tools_for_episode(job_work=job_work)])

    async def test_catalog_rejects_bad_requests_and_handles_store_failure(self):
        backend = ScriptedBackend([("inspect_job_catalog", {"job_id": None, "after_job_id": None})])
        app = self.app(backend)
        await app.start()
        self.addAsyncCleanup(app.stop)

        def inspect(args):
            call = CognitionToolCall("inspect_job_catalog", json.dumps(args))
            return json.loads(app._execute_catalog_inspection(call).output)

        for args in ({}, {"job_id": 1, "after_job_id": 0}, {"job_id": True, "after_job_id": None},
                     {"job_id": None, "after_job_id": -1}, {"job_id": 2**63, "after_job_id": None},
                     {"job_id": 1, "after_job_id": None, "enable": True}):
            self.assertEqual(inspect(args)["status"], "rejected")
        self.assertEqual(inspect({"job_id": 30, "after_job_id": None})["status"], "not_found")
        with patch.object(self.store, "catalog_summary", side_effect=RuntimeError("private path")), \
                patch.object(self.store, "catalog_page", side_effect=RuntimeError("private path")):
            await app.request_cognition("Should we add another Job?")
        self.assertIn("catalog unavailable", backend.requests[0][0])
        self.assertNotIn("private path", str(backend.requests))
        self.assertEqual(backend.results[0]["status"], "unavailable")

    async def test_projection_is_operator_only_and_separate_from_diagnostics(self):
        app = self.app(initiative=True)
        await app.start()
        self.assertIn("inspect_job_result", [tool.name for tool in app.cognition_tools()])
        app.set_goal("Exercise autonomous projections")
        self.assertNotIn("inspect_job_result", [tool.name for tool in app.acquisition_tools()])
        self.assertNotIn("inspect_job_result", [tool.name for tool in
                                                app._initiative_tools_for_episode(job_work=True)])
        self.assertIn("inspect_job_result", app._acquisition_tool_names())

        disabled = self.app(store=False)
        await disabled.start()
        self.assertNotIn("inspect_job_result", [tool.name for tool in disabled.cognition_tools()])

    async def test_exact_terminal_runs_and_pre_feature_null_report(self):
        job = self.store.create_job("Review logs")
        completed = self.terminal(job.id, JobRunStatus.COMPLETED, "all reviewed",
                                  "First finding. Second finding.")
        failed = self.terminal(job.id, JobRunStatus.FAILED, "provider failed", "Trace review.")
        stopped = self.terminal(job.id, JobRunStatus.STOPPED, report="Stopped by operator.")
        old = self.terminal(job.id, JobRunStatus.COMPLETED, "summary only")

        completed_result = await self.inspect(f"RUN{completed.id}")
        self.assertEqual((completed_result["summary"], completed_result["report"]),
                         ("all reviewed", "First finding. Second finding."))
        self.assertEqual(completed_result["record_authority"], "runtime")
        self.assertEqual(completed_result["content_provenance"], "cognition_work_product")
        self.assertEqual(completed_result["content_authority"],
                         "historical_non_authoritative")
        self.assertEqual((await self.inspect(f"RUN{failed.id}"))["summary"], "provider failed")
        self.assertEqual((await self.inspect(f"RUN{stopped.id}"))["job_run"]["status"],
                         "stopped")
        self.assertIsNone((await self.inspect(f"RUN{old.id}"))["report"])

    async def test_retrieved_at_uses_validated_aware_wall_clock(self):
        job = self.store.create_job("Review logs")
        completed = self.terminal(job.id, JobRunStatus.COMPLETED, "done")
        app = self.app()
        await app.start()
        validated_time = datetime(2026, 9, 26, 16, 30, tzinfo=UTC)
        app._aware_wall_clock = Mock(return_value=validated_time)

        result = app._execute_job_result_inspection(CognitionToolCall(
            INSPECT_JOB_RESULT_TOOL.name,
            json.dumps({"selector": f"RUN{completed.id}"}),
        ))

        app._aware_wall_clock.assert_called_once_with()
        self.assertEqual(json.loads(result.output)["retrieved_at"],
                         validated_time.isoformat())

    async def test_exact_run_missing_running_and_invalid_states(self):
        job = self.store.create_job("Review")
        app = self.app()
        await app.start()
        self.addAsyncCleanup(app.stop)
        running = self.store.create_run(job.id)
        self.store.transition_run(running.id, JobRunStatus.RUNNING)
        result = json.loads(app._execute_job_result_inspection(CognitionToolCall(
            INSPECT_JOB_RESULT_TOOL.name, json.dumps({"selector": f"RUN{running.id}"})
        )).output)
        self.assertEqual(result["scope"], "nonterminal_job_run")
        self.assertEqual(result["job_run"]["status"], "running")
        self.assertEqual(result["execution"]["scope"], "unavailable")
        for field in ("trigger", "committed_progress", "wait_reason"):
            self.assertIsNone(result["execution"][field])
        self.assertIsNone(result["summary"])
        self.assertEqual((await self.inspect("RUN" + "9" * 40))["status"], "rejected")
        interrupted = self.terminal(job.id, JobRunStatus.INTERRUPTED)
        self.assertEqual((await self.inspect(f"RUN{interrupted.id}"))["job_run"]["status"],
                         "interrupted")
        self.assertEqual((await self.inspect("RUN999"))["reason"], "job_run_not_found")
        self.assertEqual((await self.inspect("run1"))["reason"], "job_not_found")
        self.assertEqual((await self.inspect("JOB01"))["reason"], "invalid_selector")

    async def test_job_lookup_ignores_newer_non_completed_occurrences(self):
        job = self.store.create_job("Review")
        completed = self.terminal(job.id, JobRunStatus.COMPLETED, "retained", "report")
        running = self.store.create_run(job.id)
        self.store.transition_run(running.id, JobRunStatus.RUNNING)
        self.terminal(job.id, JobRunStatus.FAILED, "failed later")
        self.terminal(job.id, JobRunStatus.STOPPED)
        result = await self.inspect(f"JOB{job.id}")
        self.assertEqual(result["job_run"]["id"], completed.id)

        empty = self.store.create_job("Empty")
        self.assertEqual((await self.inspect(f"JOB{empty.id}"))["reason"],
                         "job_has_no_completed_run")
        self.assertEqual((await self.inspect("JOB999"))["reason"], "job_not_found")

    async def test_exact_name_is_trimmed_case_sensitive_and_ambiguity_is_bounded(self):
        job = self.store.create_job("Nightly Self Log Reviewer")
        completed = self.terminal(job.id, JobRunStatus.COMPLETED, "found none")
        result = await self.inspect("  Nightly Self Log Reviewer  ")
        self.assertEqual(result["job_run"]["id"], completed.id)
        self.assertEqual((await self.inspect("nightly self log reviewer"))["reason"],
                         "job_not_found")
        self.assertEqual((await self.inspect("Nightly Self"))["reason"], "job_not_found")
        self.store.create_job("Nightly Self Log Reviewer")
        ambiguous = await self.inspect("Nightly Self Log Reviewer")
        self.assertEqual(ambiguous["reason"], "ambiguous_job_name")
        self.assertEqual(len(ambiguous["candidates"]), 2)

    async def test_operator_budget_and_identical_reuse(self):
        job = self.store.create_job("Review")
        run = self.terminal(job.id, JobRunStatus.COMPLETED, "done")
        backend = ScriptedBackend([
            ("inspect_job_result", {"selector": f"RUN{run.id}"}),
            ("inspect_self", {"area": "runtime"}),
            ("inspect_job_result", {"selector": f"RUN{run.id}"}),
        ])
        app = self.app(backend)
        await app.start()
        await app.request_cognition("What did it find?")
        self.assertNotIn("inspect_job_result", backend.requests[2][1])
        self.assertEqual(backend.results[-1]["status"], "rejected")

        repeated = ScriptedBackend([
            ("inspect_job_result", {"selector": f"RUN{run.id}"}),
            ("inspect_job_result", {"selector": f"RUN{run.id}"}),
        ])
        app2 = self.app(repeated)
        await app2.start()
        await app2.request_cognition("Repeat it")
        self.assertEqual(len(repeated.requests), 3)
        self.assertEqual(repeated.results[0], repeated.results[1])
        self.assertIn("acquisitions_used: 1", repeated.requests[2][0])
        self.assertIn("acquisitions_remaining: 1", repeated.requests[2][0])

    async def test_restart_operator_episode_reads_reopened_durable_result(self):
        job = self.store.create_job("Nightly Self Log Reviewer")
        run = self.terminal(
            job.id, JobRunStatus.COMPLETED, "No application failures were found.",
            "The prior run inspected its bounded logs. It reported no application failures.",
        )
        self.store.close()
        self.store = SQLiteJobStore(self.path)
        backend = ScriptedBackend([
            ("inspect_job_result", {"selector": "Nightly Self Log Reviewer"}),
        ])
        app = self.app(backend)
        await app.start()
        answer = await app.request_cognition("What did it find last night?")
        self.assertEqual(backend.results[0]["job_run"]["id"], run.id)
        self.assertIn("previous JobRun", answer)
        instructions = backend.requests[1][0]
        self.assertIn("runtime-owned durable metadata", instructions)
        self.assertIn("not fresh current runtime evidence", instructions)
        self.assertIn(
            "persistent-memory evidence supports that memory claim", instructions
        )
        self.assertIn(
            "current conditions unless independent fresh evidence establishes the "
            "current claim", instructions
        )
