"""Scripted JobRun and optional real Linux simulation checks."""

import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

from embodied_runtime import simulation
from embodied_runtime.simulation import resources
from embodied_runtime.expenditure import Ledger
from embodied_runtime.app import ApplicationOptions, REPORT_JOB_OUTCOME_TOOL, RobotApplication
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


PLAN = dict(intent="explore", hypothesis="Baseline stays upright",
            success_criterion="No baseline fall", rationale="Fixed comparison seed")


class SimulationTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, calls, *, enabled=True, auto=False):
        root = Path(self.enterContext(TemporaryDirectory()))
        jobs = SQLiteJobStore(root / "jobs.sqlite3")
        workspaces = FilesystemJobWorkspaceStore(root / "workspaces")
        backend = ScriptedBackend(calls)
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, jobs_auto_continue=auto),
            platform_provider=Platform(), cognition_backend=backend,
            job_store=jobs, job_workspace_store=workspaces)
        await app.start()
        self.addAsyncCleanup(app.stop)
        if enabled:
            message, _ = await RuntimeConsole(app).execute_async("job simulation start")
            self.assertIn("job work RUN1", message)
            binding = app.current_job_run
            self.assertIsNone(jobs.get_schedule(binding.job.id))
        else:
            binding = app.start_job_run(jobs.create_job(simulation.JOB_NAME, simulation.ASSIGNMENT).id)
        return app, backend, binding

    async def test_reuse_preserves_definition_and_conflicts_never_overwrite(self):
        app, _, first = await self.start([])
        app.finish_job_run(JobRunStatus.STOPPED)
        second = app.start_simulation()
        self.assertEqual(first.job.id, second.job.id)
        self.assertNotEqual(first.run.id, second.run.id)
        app.finish_job_run(JobRunStatus.STOPPED)
        app.jobs.set_job_description(first.job.id, "local edits")
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            app.start_simulation()
        self.assertEqual(app.jobs.get_job(first.job.id).description, "local edits")
        self.assertEqual(len(app.jobs.list_jobs()), 1)

    async def test_cutoffs_prevent_launch(self):
        with patch.object(asyncio, "create_subprocess_exec") as spawn, \
                patch.object(sys, "platform", "linux"):
            for available, temp, reason in ((100, 39, "128 MiB"), (150000, 75, "thermal"),
                                            (None, None, "unavailable")):
                with patch.object(resources, "memory", return_value=(available, 0)), \
                        patch.object(resources, "temperature", return_value=temp):
                    with self.assertRaisesRegex(simulation.Refusal, reason) as failure:
                        await simulation.benchmark()
                    self.assertEqual(failure.exception.phase, "admission")
                    self.assertEqual(failure.exception.measurements["available_before_kib"], available)
            spawn.assert_not_awaited()

    def test_mira_memory_budget_and_worker_high_water(self):
        samples = [(142 * 1024, 12000), (89 * 1024, 12100), (72 * 1024, 12300),
                   (72 * 1024 - 1, 12050), (141 * 1024, 12025)]
        with patch.object(resources, "memory", side_effect=samples), \
                patch.object(resources, "temperature", return_value=39.7), \
                patch.object(resources, "worker_peak", side_effect=[51000, 53000, None]):
            monitor = resources.Monitor(simulation.Limits())
            monitor.check()
            monitor.check(123)
            monitor.check(123)
            with self.assertRaises(simulation.Refusal) as refused:
                monitor.check(123)
            monitor.finish()
        self.assertEqual(refused.exception.phase, "running")
        data = refused.exception.measurements
        self.assertEqual(data["available_min_kib"], 72 * 1024 - 1)
        self.assertEqual(data["available_after_kib"], 141 * 1024)
        self.assertEqual(data["peak_rss_kib"], 53000)
        self.assertEqual(data["swap_delta_kib"], 25)
        self.assertEqual(data["swap_peak_kib"], 12300)

    def test_deployment_limits(self):
        with patch.dict(os.environ, EMBODIED_SIMULATION_START_MIB="150",
                        EMBODIED_SIMULATION_CPU_S="40"):
            self.assertEqual(simulation.Limits.load().start_mib, 150)
            self.assertEqual(simulation.Limits.load().cpu_s, 40)
            for value in ("151", "0", "abc"):
                os.environ["EMBODIED_SIMULATION_RESERVE_MIB"] = value
                with self.assertRaises(ValueError):
                    simulation.Limits.load()

    async def test_research_cost_is_scoped_and_blocks_next_episode(self):
        with patch.dict(os.environ, EMBODIED_SIMULATION_DAILY_USD="0.05"):
            app, backend, binding = await self.start([
                ("simulate_gait", dict(**PLAN, candidates=4, seed=19))])
            ledger = Ledger(Path(self.enterContext(TemporaryDirectory())) / "cost.db",
                            agent="test", session="R1", timezone="UTC")
            self.addCleanup(ledger.close)
            app.observability.ledger = ledger
            def charge():
                app.observability.provider_call("test", "test", "initial", reported_cost_usd="0.06")
            charge()  # unrelated traffic
            async def measure(**kwargs):
                charge()
                return dict(simulation_only=True, cpu_s=26.5, wall_s=28.25)
            with patch.object(simulation, "benchmark", side_effect=measure):
                await app.work_job_run_once(binding.run.id)
            charge()
            view = json.loads(RuntimeConsole(app).execute("job simulation budget")[0])
            self.assertEqual(view["known_usd"], "0.060000")
            console = RuntimeConsole(app)
            self.assertIn("Known USD 0.180000", (await console.execute_async("cost session"))[0])
            self.assertIn("simulation / cognition", console.execute("cost")[0])
            self.assertIn("JOB1 Tend to my motor skills", console.execute("cost jobs")[0])
            self.assertIn("Known USD 0.060000", console.execute("cost run RUN1")[0])
            self.assertEqual(view["usage"]["provider_calls"], 1)
            self.assertEqual(view["cpu_remaining_s"], 573.5)
            self.assertEqual(view["wall_remaining_s"], 571.75)
            self.assertIn("simulation_daily_budget", backend.requests[0][0])
            with self.assertRaisesRegex(RuntimeError, "threshold reached"):
                app.start_simulation()

    async def test_zero_remaining_prevents_cognition_and_grant(self):
        app, backend, binding = await self.start([])
        with patch.dict(os.environ, EMBODIED_SIMULATION_DAILY_CPU_S="0"):
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                await app.work_current_job_once()
            self.assertFalse(backend.requests)
            app.finish_job_run(JobRunStatus.STOPPED)
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                app.start_simulation()
            self.assertEqual(len(app.jobs.list_runs(binding.job.id)), 1)

    async def test_battery_guard_rechecks_before_launch(self):
        from embodied_runtime.state import PowerState
        app, backend, binding = await self.start([])
        current = app._validate_job_work_preconditions()
        args = json.dumps(dict(**PLAN, candidates=2, seed=7))
        with patch.object(app, "refresh_power_state", return_value=PowerState(battery_voltage_v=7.1)), \
                patch.object(simulation, "benchmark") as worker:
            result = await app._simulate_gait(CognitionToolCall("simulate_gait", args), current, current[2])
            self.assertEqual(json.loads(result.output)["phase"], "budget")
            worker.assert_not_called()
            self.assertEqual(app.simulation_budget()["cpu_remaining_s"], 600)

    async def test_admission_recovery_in_same_run(self):
        call = ("simulate_gait", {**PLAN, "candidates": 1, "seed": 42})
        app, backend, binding = await self.start([call, call], auto=True)
        with patch.object(simulation, "benchmark", side_effect=[
                simulation.Refusal("low memory", "admission", {}), {"simulation_only": True}]):
            result = await app.work_job_run_once(binding.run.id)
            self.assertEqual(result.readiness.value, "after_delay")
            self.assertEqual(app.simulation_budget()["cpu_remaining_s"], 600)
            self.assertEqual(app.simulation_budget()["wall_remaining_s"], 600)
            self.assertEqual(result.delay_seconds, 30)
            context = app._context_for_run(binding.run.id)
            self.assertFalse(context.simulation_attempted)
            self.assertIsNone(context.continuation.event_type)
            app._offer_job_continuation()
            self.assertIsNone(context.active_work_task)
            with patch.object(app, "_monotonic", return_value=context.continuation.eligible_at_monotonic):
                app._offer_job_continuation()
                await context.active_work_task
        entries = app.jobs.simulation_history(binding.job.id)
        self.assertEqual([e["outcome"]["status"] for e in entries], ["completed", "refused"])
        self.assertEqual([e["attempt"] for e in entries], [2, 1])
        self.assertTrue(context.simulation_attempted)
        self.assertEqual(backend.results[-1]["status"], "applied")

    async def test_resource_retry_bound_and_post_launch_refusal(self):
        for phase, attempts in (("admission", 3), ("running", 1)):
            call = ("simulate_gait", {**PLAN, "candidates": 0, "seed": 7})
            app, backend, binding = await self.start([call] * attempts)
            with patch.object(simulation, "benchmark",
                              side_effect=simulation.Refusal("low memory", phase, {})):
                for attempt in range(attempts):
                    result = await app.work_job_run_once(binding.run.id)
                    if attempt + 1 < attempts:
                        self.assertEqual(result.disposition.value, "continue")
                        self.assertEqual(result.readiness.value, "after_delay")
                        self.assertEqual(result.delay_seconds, 30)
            self.assertEqual(result.disposition.value, "failed")
            self.assertFalse(backend.results[-1]["retryable"])
            self.assertIsNone(app.current_job_run)

    async def test_unoffered_action_is_denied(self):
        app, backend, _ = await self.start([("orient_body", {"yaw": 10, "pitch": 0})])
        await app.work_current_job_once()
        self.assertEqual(backend.results[0]["status"], "rejected")

    async def test_simulation_scope_and_result(self):
        app, backend, binding = await self.start([
            ("workspace_list", {"directory": "", "cursor": None}),
            ("simulate_gait", {**PLAN, "candidates": 3, "seed": 4})])
        with patch.object(simulation, "benchmark", return_value={"simulation_only": True}) as run:
            await app.work_current_job_once()
            run.assert_awaited_once_with(candidates=3, seed=4, limits=simulation.Limits.load())
        self.assertEqual(set(backend.requests[0][1]),
                         {"workspace_list", "workspace_read", "simulate_gait", "inspect_capability_catalog",
                          "inspect_gait_candidates"})
        report = backend.results[-1]
        self.assertEqual(report["status"], "applied")
        self.assertIn("simulate_gait status=applied", backend.requests[-1][0])
        saved = app.job_workspaces.read(binding.job.id, f"simulation/RUN{binding.run.id}.json")
        self.assertEqual(json.loads(saved.content)["run_id"], binding.run.id)
        self.assertNotIn(simulation.TOOL, app._effect_tools_for_episode(job_work=True))
        self.assertNotIn(simulation.TOOL, app.initiative_tools())

    async def test_wrong_job_and_stale_binding(self):
        app, backend, binding = await self.start([], enabled=False)
        call = CognitionToolCall("simulate_gait", json.dumps(dict(**PLAN, candidates=1, seed=7)))
        current = app._validate_job_work_preconditions()
        with patch.object(simulation, "benchmark") as run:
            self.assertNotIn(simulation.TOOL, app._effect_tools_for_episode(job_work=True))
            for authority in (None, current):
                result = await app._simulate_gait(call, authority, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
            run.assert_not_awaited()

    async def test_bad_parameters_and_worker_error(self):
        app, backend, binding = await self.start([])
        current = app._validate_job_work_preconditions()
        with patch.object(simulation, "benchmark", side_effect=RuntimeError("timeout")) as run:
            for count in (True, -1, 13, 1.5, "1"):
                args = json.dumps(dict(**PLAN, candidates=count, seed=0))
                result = await app._simulate_gait(CognitionToolCall("simulate_gait", args),
                                                  current, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
            run.assert_not_awaited()
            call = CognitionToolCall("simulate_gait", json.dumps(dict(**PLAN, candidates=1, seed=7)))
            for _ in range(2):
                result = await app._simulate_gait(call, current, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
            run.assert_awaited_once()
            self.assertFalse(app._simulation_busy)

    async def test_precommit_and_deliberate_replication(self):
        app, backend, first = await self.start([])
        params = dict(**PLAN, candidates=0, seed=7)
        async def invoke():
            current = app._validate_job_work_preconditions()
            call = CognitionToolCall("simulate_gait", json.dumps(params))
            return json.loads((await app._simulate_gait(call, current, current[2])).output)

        async def worker(**kwargs):
            row = app.jobs.simulation_history(first.job.id)[0]
            self.assertEqual(row["outcome"]["status"], "unconfirmed")
            self.assertEqual(row["plan"]["hypothesis"], PLAN["hypothesis"])
            return dict(simulation_only=True, seed=kwargs["seed"], candidates=kwargs["candidates"])

        with patch.object(simulation, "benchmark", side_effect=worker) as run:
            params["rationale"] = " "
            self.assertEqual((await invoke())["status"], "rejected")
            self.assertEqual(app.jobs.simulation_history(first.job.id), [])
            params.update(PLAN)
            self.assertEqual((await invoke())["status"], "applied")
            app.finish_job_run(JobRunStatus.COMPLETED, "done")
            app.start_simulation()
            params["seed"] = 42
            self.assertEqual((await invoke())["status"], "rejected")
            run.assert_awaited_once()
            params.update(intent="replicate", rationale="Verify repeatability")
            self.assertEqual((await invoke())["status"], "applied")
            self.assertEqual(run.await_count, 2)
        console = RuntimeConsole(app)
        rows = json.loads(console.execute("job simulation history JOB1 RUN1")[0])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["plan"]["seed"], 7)
        self.assertEqual(app.jobs.simulation_history(2), [])

    async def test_ledger_failure_blocks_worker_and_cancellation_is_recorded(self):
        app, _, binding = await self.start([])
        current = app._validate_job_work_preconditions()
        call = CognitionToolCall("simulate_gait", json.dumps(dict(**PLAN, candidates=2, seed=7)))
        with patch.object(simulation, "benchmark", side_effect=asyncio.CancelledError) as run:
            with patch.object(app.jobs, "plan_simulation", side_effect=sqlite3.OperationalError):
                result = await app._simulate_gait(call, current, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
                run.assert_not_awaited()
            with self.assertRaises(asyncio.CancelledError):
                await app._simulate_gait(call, current, current[2])
        row = app.jobs.simulation_history(binding.job.id)[0]
        self.assertEqual(row["outcome"]["status"], "cancelled")
        self.assertFalse(app._simulation_busy)

    async def test_history_survives_reopen_and_reaches_next_prompt(self):
        app, backend, binding = await self.start([])
        plan = simulation.experiment_plan(**PLAN, candidates=2, seed=7)
        app.jobs.plan_simulation(binding.job.id, binding.run.id, 1, plan)
        path = app.jobs._connection.execute("PRAGMA database_list").fetchone()[2]
        reopened = SQLiteJobStore(path)
        try:
            self.assertEqual(reopened.simulation_history(1)[0]["outcome"]["status"], "unconfirmed")
        finally:
            reopened.close()
        app.finish_job_run(JobRunStatus.FAILED, "interrupted")
        app.start_simulation()
        await app.work_current_job_once()
        self.assertIn(PLAN["hypothesis"], backend.requests[0][0])
        self.assertIn("unconfirmed", backend.requests[0][0])

    def test_training_evidence_keeps_both_trials_and_stable_selection(self):
        gait = simulation.gait
        def measure(engine, mu, params):
            i = order.setdefault(tuple(params), len(order))
            fallen = i == 2 and mu == 0.8
            x = (1, 0, 5, 1, 2)[i]
            y = -1.5 if i == 4 and mu == 1.1 else 0
            return dict(forward_m=x, lateral_m=y, score=x-abs(y)-int(fallen),
                        elapsed_s=0.32 if fallen else 31, fallen=fallen)

        order = {}
        with patch.object(gait, "padded_model", side_effect=lambda engine, mu: mu), \
                patch.object(gait, "rollout", side_effect=measure) as rollout:
            report = gait.experiment(Mock(__version__="test"), 3, 7)
        self.assertEqual(rollout.call_count, 13)
        rows = report["controllers"]
        self.assertEqual([r["rank"] for r in rows], [1, 4, None, 2, 3])
        self.assertEqual([r["selection"] for r in rows],
                         ["selected", "lower_training_score", "training_fall",
                          "lost_tie_break", "lower_training_score"])
        self.assertEqual(rows[2]["trials"][0]["elapsed_s"], 0.32)
        self.assertFalse(rows[2]["trials"][1]["fallen"])
        self.assertIsNone(rows[2]["training_score"])
        self.assertEqual(rows[4]["training_score"], 0.5)
        self.assertEqual(report["candidate_summary"]["mean_score"], 0.75)
        self.assertEqual(report["candidate_summary"]["disqualified"], 1)
        self.assertEqual(report["candidate_summary"]["falls_by_friction"][1]["count"], 0)
        json.dumps(report, allow_nan=False)

    def test_max_search_no_upright_samples_and_replay(self):
        gait = simulation.gait
        def measure(engine, mu, params):
            return dict(fallen=params not in (gait.BASELINE, gait.IDLE), score=0, elapsed_s=1)
        with patch.object(gait, "padded_model", return_value=None), \
                patch.object(gait, "rollout", side_effect=measure):
            replay = gait.experiment(Mock(__version__="test"), 0, 42)
            search = gait.experiment(Mock(__version__="test"), gait.MAX_CANDIDATES, 42)
        self.assertNotIn("controllers", replay)
        self.assertEqual(replay["rollouts"], 2)
        self.assertEqual(len(search["controllers"]), gait.MAX_CANDIDATES + 2)
        self.assertEqual(search["candidate_summary"]["upright_both"], 0)
        self.assertIsNone(search["candidate_summary"]["max_score"])
        self.assertIsNone(search["candidate_summary"]["mean_score"])
        self.assertEqual(search["rollouts"], 31)

    async def test_candidate_lookup_in_operator_and_both_job_read_slots(self):
        lookup = ("inspect_gait_candidates", {"run_id": 1})
        for first in (True, False):
            app, backend, binding = await self.start([])
            plan = simulation.experiment_plan(**PLAN, candidates=1, seed=7)
            app.jobs.plan_simulation(1, 1, 1, plan)
            outcome = dict(status="completed", evaluation={}, improved=False,
                           controllers=[dict(controller="candidate_1")], candidate_summary={})
            app.jobs.finish_simulation(1, 1, 1, outcome)
            app.finish_job_run(JobRunStatus.COMPLETED, "done")
            backend.calls.append(lookup)
            await app.request_cognition("Review candidate evidence for RUN1")
            self.assertEqual(backend.results[0]["controllers"], outcome["controllers"])
            self.assertNotIn("controllers", app.jobs.simulation_history(1)[0]["outcome"])
            self.assertEqual(simulation.candidate_evidence(app.jobs, 1, job_id=2)["status"], "unavailable")
            with self.assertRaises(ValueError):
                simulation.candidate_evidence(app.jobs, True)
            reads = [lookup, ("inspect_capability_catalog", {"name": "simulate_gait"})]
            backend.calls.extend(reads if first else reads[::-1])
            backend.calls.append(("simulate_gait", dict(**PLAN, seed=8, candidates=1)))
            next_run = app.start_simulation()
            with patch.object(simulation, "benchmark", return_value={"simulation_only": True}) as worker:
                await app.work_job_run_once(next_run.run.id)
            worker.assert_awaited_once_with(candidates=1, seed=8, limits=simulation.Limits.load())
            self.assertEqual(backend.results[1 if first else 2]["controllers"], outcome["controllers"])
            self.assertEqual(simulation.candidate_evidence(app.jobs, 2)["status"], "unavailable")
            self.assertNotIn(simulation.INSPECT, app.initiative_tools())

    async def test_running_cutoff_reaps_before_final_sample(self):
        process = AsyncMock(returncode=None, pid=42)
        process.kill = Mock()
        def snapshot():
            if process.wait.await_count:
                return (143360, 101)
            return (145408 if not process.kill.called and not spawn.await_count else 65536, 100)

        with patch.object(asyncio, "create_subprocess_exec", return_value=process) as spawn, \
                patch.object(sys, "platform", "linux"), \
                patch.object(resources, "memory", side_effect=snapshot), \
                patch.object(resources, "temperature", return_value=None), \
                patch.object(resources, "worker_peak", return_value=51000):
            with self.assertRaises(simulation.Refusal) as stopped:
                await simulation.benchmark()
        process.kill.assert_called_once()
        process.wait.assert_awaited_once()
        self.assertEqual(stopped.exception.phase, "running")
        self.assertEqual(stopped.exception.measurements["available_after_kib"], 143360)
        self.assertEqual(stopped.exception.measurements["swap_delta_kib"], 1)

    def test_worker_peak_uses_current_address_space(self):
        with patch.object(Path, "read_text", return_value="VmPeak: 190000 kB\nVmHWM: 52000 kB"):
            self.assertEqual(resources.worker_peak(123), 52000)
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            self.assertIsNone(resources.worker_peak(123))

    async def test_cancel_and_timeout_reap_child(self):
        for cancel in (False, True):
            process = AsyncMock(returncode=None)
            process.kill = Mock()
            with patch.object(resources, "memory", return_value=(300000, 0)), \
                    patch.object(asyncio, "create_subprocess_exec", return_value=process), \
                    patch.object(sys, "platform", "linux"):
                task = asyncio.create_task(simulation.benchmark(timeout=0.01))
                await asyncio.sleep(0)
                if cancel:
                    task.cancel()
                with self.assertRaises(asyncio.CancelledError if cancel else RuntimeError):
                    await task
                process.kill.assert_called_once()
                process.wait.assert_awaited_once()

    @unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("mujoco"),
                         "optional Linux simulation extra")
    async def test_real_job_search(self):
        app, backend, binding = await self.start([
            ("simulate_gait", {**PLAN, "candidates": 1, "seed": 7}),
            (REPORT_JOB_OUTCOME_TOOL.name, {"disposition": "completed",
             "summary": "Simulation only", "report": "Checked saved gait",
             "readiness": None, "delay_seconds": None}),
        ])
        console = RuntimeConsole(app)
        message, _ = await console.execute_async(f"job work RUN{binding.run.id}")
        self.assertIn("action_status: applied", message)
        self.assertIn("Checked saved gait", console.execute("job result RUN1")[0])
        self.assertIn("peak_rss_kib", console.execute("job file JOB1 simulation/RUN1.json")[0])
        result = backend.results[0]
        self.assertEqual(result["status"], "applied", result)
        self.assertTrue(result["simulation_only"])
        self.assertEqual(result["rollouts"], 9)
        budget = app.simulation_budget()
        self.assertAlmostEqual(budget["cpu_remaining_s"], 600 - result["cpu_s"], delta=.0011)
        self.assertAlmostEqual(budget["wall_remaining_s"], 600 - result["wall_s"], delta=.0011)
        self.assertEqual(budget["usage"]["open_workers"], 0)
        self.assertNotIn("controllers", result)
        self.assertEqual(result["candidate_summary"]["sampled"], 1)
        detail = json.loads(console.execute("job simulation candidates RUN1")[0])
        self.assertEqual(len(detail["controllers"]), 3)
        self.assertEqual(detail["candidate_summary"], result["candidate_summary"])
        self.assertEqual(detail["controllers"][0]["parameters"]["amplitude_rad"],
                         simulation.gait.BASELINE[0])
        self.assertIn(result["winner"], ("baseline", "idle", "candidate"))
        self.assertFalse(result["baseline"]["fallen"])
        self.assertAlmostEqual(result["baseline"]["forward_m"], 0.07234641, delta=0.003)
        self.assertGreater(result["peak_rss_kib"], 0)
