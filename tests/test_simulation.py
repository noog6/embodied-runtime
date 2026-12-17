"""Scripted JobRun and optional real Linux simulation checks."""

import asyncio
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

from embodied_runtime import simulation
from embodied_runtime.app import ApplicationOptions, REPORT_JOB_OUTCOME_TOOL, RobotApplication
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


class SimulationTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, calls, *, enabled=True):
        root = Path(self.enterContext(TemporaryDirectory()))
        jobs = SQLiteJobStore(root / "jobs.sqlite3")
        workspaces = FilesystemJobWorkspaceStore(root / "workspaces")
        backend = ScriptedBackend(calls)
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True),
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
            with patch.object(Path, "read_text", return_value="MemAvailable: 100 kB"):
                with self.assertRaisesRegex(RuntimeError, "128 MiB"):
                    await simulation.benchmark()
            with patch.object(Path, "read_text", return_value="75000"):
                with self.assertRaisesRegex(RuntimeError, "thermal"):
                    await simulation.benchmark()
            spawn.assert_not_awaited()

    async def test_unoffered_action_is_denied(self):
        app, backend, _ = await self.start([("orient_body", {"yaw": 10, "pitch": 0})])
        await app.work_current_job_once()
        self.assertEqual(backend.results[0]["status"], "rejected")

    async def test_simulation_scope_and_result(self):
        app, backend, binding = await self.start([
            ("workspace_list", {"directory": "", "cursor": None}),
            ("simulate_gait", {"candidates": 3, "seed": 4})])
        with patch.object(simulation, "benchmark", return_value={"simulation_only": True}) as run:
            await app.work_current_job_once()
            run.assert_awaited_once_with(candidates=3, seed=4)
        self.assertEqual(set(backend.requests[0][1]),
                         {"workspace_list", "workspace_read", "simulate_gait"})
        report = backend.results[-1]
        self.assertEqual(report["status"], "applied")
        self.assertIn("simulate_gait status=applied", backend.requests[-1][0])
        saved = app.job_workspaces.read(binding.job.id, f"simulation/RUN{binding.run.id}.json")
        self.assertEqual(json.loads(saved.content)["run_id"], binding.run.id)
        self.assertNotIn(simulation.TOOL, app._effect_tools_for_episode(job_work=True))
        self.assertNotIn(simulation.TOOL, app.initiative_tools())

    async def test_wrong_job_and_stale_binding(self):
        app, backend, binding = await self.start([], enabled=False)
        call = CognitionToolCall("simulate_gait", '{"candidates":1,"seed":7}')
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
                args = json.dumps(dict(candidates=count, seed=0))
                result = await app._simulate_gait(CognitionToolCall("simulate_gait", args),
                                                  current, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
            run.assert_not_awaited()
            call = CognitionToolCall("simulate_gait", '{"candidates":1,"seed":7}')
            for _ in range(2):
                result = await app._simulate_gait(call, current, current[2])
                self.assertEqual(json.loads(result.output)["status"], "rejected")
            run.assert_awaited_once()
            self.assertFalse(app._simulation_busy)

    async def test_cancel_and_timeout_reap_child(self):
        for cancel in (False, True):
            process = AsyncMock(returncode=None)
            process.kill = Mock()
            with patch.object(simulation, "check_resources", return_value=None), \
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
            ("simulate_gait", {"candidates": 1, "seed": 7}),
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
        self.assertIn(result["winner"], ("baseline", "idle", "candidate"))
        self.assertFalse(result["baseline"]["fallen"])
        self.assertAlmostEqual(result["baseline"]["forward_m"], 0.07234641, delta=0.003)
        self.assertGreater(result["peak_rss_kib"], 0)
