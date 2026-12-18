"""Offline readiness checks across separate runtime instances and one durable catalog."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition import CognitionError
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobRunStatus, JobTriggerType, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_job_execution import Platform, JobBackend


class PrecheckTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'jobs.db'
        self.now = datetime(2026, 10, 1, tzinfo=UTC)
        store = SQLiteJobStore(self.path)
        job = store.create_job("Review readiness")
        store.set_trigger(job.id, JobTriggerType.RUNTIME_READY)
        store.set_precheck(job.id, 30)
        store.close()

    def build(self, prompt=None, disposition="completed"):
        store = SQLiteJobStore(self.path)
        backend = JobBackend(disposition)
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, startup_prompt=prompt),
            platform_provider=Platform(), cognition_backend=backend, job_store=store,
            wall_clock=lambda: self.now)
        self.addAsyncCleanup(app.stop)
        return app, backend

    async def launch(self, expected, **kwargs):
        app, backend = self.build(**kwargs)
        await app.start()
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(bool(backend.requests), expected, app.jobs.get_precheck(1))
        return app

    async def test_restarts_do_not_slide_expiry_or_create_phantom_runs(self):
        first = await self.launch(True)
        self.assertEqual(first.jobs.get_precheck(1)["baseline_run"], 1)
        await first.stop()
        self.now += timedelta(minutes=29)
        second = await self.launch(False)
        self.assertIn("Skipped starts: 1", RuntimeConsole(second).execute("job precheck JOB1")[0])
        self.assertEqual(len(second.jobs.list_runs(1)), 1)
        self.assertIsNone(second.active_goal)
        self.assertFalse(second._pending_job_triggers)
        await second.stop()
        self.now += timedelta(minutes=1)
        third = await self.launch(True)
        self.assertEqual(third.jobs.get_precheck(1)["reason"], "review_due")
        self.assertEqual(third.jobs.get_precheck(1)["baseline_run"], 2)

    async def test_changes_and_clock_rollback_require_review(self):
        await (await self.launch(True)).stop()
        app = await self.launch(True, prompt="changed")
        self.assertEqual(app.jobs.get_precheck(1)["reason"], "declarations_changed")
        app.jobs.set_job_description(1, "Updated instructions")
        await app.stop()
        await (await self.launch(True, prompt="changed")).stop()
        self.now -= timedelta(minutes=1)
        await self.launch(True, prompt="changed")

    async def test_manual_start_and_intervening_failure(self):
        await (await self.launch(True)).stop()
        app = await self.launch(False)
        app.start_job_run(1)
        app.finish_job_run(JobRunStatus.FAILED, "failure")
        await app.stop()
        restarted = await self.launch(True)
        self.assertEqual(restarted.jobs.get_precheck(1)["reason"], "intervening_run")

    async def test_console_and_trigger_removal(self):
        app, _ = self.build()
        console = RuntimeConsole(app)
        self.assertIn("off", console.execute("job precheck JOB1 off")[0])
        for bad in ("0", "1441", "-1", "30 extra"):
            console.execute(f"job precheck JOB1 {bad}")
            self.assertIsNone(app.jobs.get_precheck(1))
        self.assertIn("60 minutes", console.execute("job precheck JOB1 60")[0])
        app.jobs.remove_trigger(1, JobTriggerType.RUNTIME_READY)
        self.assertIsNone(app.jobs.get_precheck(1))
        self.assertIn("trigger first", console.execute("job precheck JOB1 5")[0])
        await app.start()

    async def test_uncertainty_or_audit_failure_runs_full_job(self):
        await (await self.launch(True)).stop()
        app, backend = self.build()
        with patch.object(app.jobs, "note_precheck", side_effect=RuntimeError("db")):
            await app.start()
            for _ in range(20):
                await asyncio.sleep(0)
        self.assertTrue(backend.requests)
        await app.stop()
        with patch("embodied_runtime.jobs.precheck.fingerprint", side_effect=RuntimeError("missing")):
            app = await self.launch(True)
            self.assertEqual(app.jobs.get_precheck(1)["reason"], "readiness_uncertain")

    async def test_degraded_provider_preparation_bypasses_fresh_baseline(self):
        await (await self.launch(True)).stop()
        app, backend = self.build()
        with patch.object(backend, "prepare", side_effect=CognitionError("offline")):
            await app.start()
            for _ in range(20):
                await asyncio.sleep(0)
        self.assertTrue(backend.requests)
        self.assertEqual(app.jobs.get_precheck(1)["reason"], "readiness_uncertain")
        self.assertEqual(app.jobs.get_precheck(1)["baseline_run"], 1)
        await app.stop()
        await self.launch(True)

    async def test_nonready_event_still_activates_immediately(self):
        first = await self.launch(True)
        first.jobs.set_trigger(1, JobTriggerType.POWER_ATTENTION_REQUIRED)
        await first.stop()
        app = await self.launch(False)
        self.assertTrue(await app._activate_triggered_jobs(JobTriggerType.POWER_ATTENTION_REQUIRED))
        self.assertEqual(len(app.jobs.list_runs(1)), 2)

    async def test_unsuccessful_first_review_does_not_seed_reuse(self):
        first = await self.launch(True, disposition="failed")
        self.assertIsNone(first.jobs.get_precheck(1)["baseline_run"])
        await first.stop()
        await self.launch(True)

    async def test_reconfiguring_during_review_cannot_seed_new_policy(self):
        app, backend = self.build()
        await app.start()
        app.jobs.set_precheck(1, 15)
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertTrue(backend.requests)
        self.assertIsNone(app.jobs.get_precheck(1)["baseline_run"])
        await app.stop()
        await self.launch(True)
