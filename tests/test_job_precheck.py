"""Offline readiness checks across separate runtime instances and one durable catalog."""

import asyncio
import sqlite3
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
from embodied_runtime.jobs.focus import JobFocusProposal
from embodied_runtime.jobs.procedure import ProcedureProposal
from tests.test_job_procedures import candidate, ProcedureBackend


class PrecheckTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'jobs.db'
        self.now = datetime(2026, 10, 1, tzinfo=UTC)
        store = SQLiteJobStore(self.path)
        job = store.create_job("Review readiness")
        store.set_trigger(job.id, JobTriggerType.RUNTIME_READY)
        store.set_precheck(job.id, 30)
        store.close()

    def build(self, prompt=None, disposition="completed", backend=None):
        store = SQLiteJobStore(self.path)
        backend = backend or JobBackend(disposition)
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

    def seed_focus(self, status="blocked"):
        store = SQLiteJobStore(self.path)
        try:
            store.set_carry_forward_enabled(1, True)
            run = store.create_run(1)
            store.transition_run(run.id, JobRunStatus.RUNNING)
            store.transition_run(run.id, JobRunStatus.COMPLETED, result_report="Prior review")
            return store.administer_focus(1, JobFocusProposal(
                "set", "Can existing tools establish handset receipt?", status,
                "No delivery evidence" if status == "blocked" else None), run.id)
        finally:
            store.close()

    async def test_blocked_focus_reuses_review_without_refreshing_or_disclosing_focus(self):
        original = self.seed_focus()
        first = await self.launch(True)
        policy = first.jobs.get_precheck(1)
        self.assertEqual(policy["baseline_run"], 2)
        self.assertNotIn(original.question, str(policy))
        await first.stop()
        self.now += timedelta(minutes=5)
        second = await self.launch(False)
        console = RuntimeConsole(second)
        before = second.jobs.get_precheck(1)
        shown = console.execute("job precheck JOB1")[0]
        self.assertIn("Skip (unchanged, blocked focus", shown)
        self.assertNotIn(original.blocker, shown)
        self.assertEqual(second.jobs.get_precheck(1), before)
        self.assertEqual(second.jobs.get_focus(1), original)
        second.jobs.administer_focus(1, JobFocusProposal(
            "set", original.question, "blocked", "New blocker"), original.source_run_id)
        self.assertIn("Full review (declarations_changed", console.execute("job precheck JOB1")[0])
        await second.stop()
        third = await self.launch(True)
        self.assertEqual(third.jobs.get_precheck(1)["baseline_run"], 3)

    async def test_open_focus_explained_at_configuration_and_always_reviewed(self):
        self.seed_focus("open")
        first = await self.launch(True)
        self.assertEqual(first.jobs.get_precheck(1)["reason"], "open_focus")
        self.assertIn("Full review (open_focus)", RuntimeConsole(first).execute("job precheck JOB1 30")[0])
        await first.stop()
        second = await self.launch(True)
        self.assertIsNone(second.jobs.get_precheck(1)["baseline_run"])

    async def test_carry_forward_without_focus_can_skip(self):
        store = SQLiteJobStore(self.path)
        store.set_carry_forward_enabled(1, True)
        store.close()
        await (await self.launch(True)).stop()
        await self.launch(False)

    async def test_focus_changed_during_work_does_not_seed_skip(self):
        focus = self.seed_focus()
        app, backend = self.build()
        await app.start()
        app.jobs.administer_focus(1, JobFocusProposal(
            "set", focus.question, "blocked", "Changed while working"), focus.source_run_id)
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertTrue(backend.requests)
        self.assertIsNone(app.jobs.get_precheck(1)["baseline_run"])

    async def test_active_procedure_reuse_and_replacement(self):
        def activate(store, name):
            store.seed_procedure(1, ProcedureProposal(**candidate(name=name)))
            version = store.get_procedure(1, "pending")["version"]
            store.review_procedure(1, version, activate=True)

        store = SQLiteJobStore(self.path)
        store.set_procedure_enabled(1, True)
        activate(store, "Original")
        store.close()
        await (await self.launch(True, backend=ProcedureBackend())).stop()
        second = await self.launch(False, backend=ProcedureBackend())
        activate(second.jobs, "Replacement")
        self.assertIn("active PROC2", RuntimeConsole(second).execute("job precheck JOB1")[0])
        await second.stop()
        third = await self.launch(True, backend=ProcedureBackend())
        self.assertEqual(third.jobs.get_precheck(1)["reason"], "declarations_changed")

    async def test_guidance_read_failure_cannot_skip_or_expose_exception(self):
        self.seed_focus()
        await (await self.launch(True)).stop()
        app, backend = self.build()
        original = app.jobs.get_focus
        with patch.object(app.jobs, "get_focus", side_effect=[RuntimeError("private"), original(1)]):
            await app.start()
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertTrue(backend.requests)
        self.assertEqual(app.jobs.get_precheck(1)["reason"], "guidance_unavailable")
        self.assertEqual(app.jobs.get_precheck(1)["baseline_run"], 2)

    async def test_experiment_is_always_ineligible(self):
        app = await self.launch(True)
        job = app.jobs.create_procedure_experiment()
        app.jobs.set_job_enabled(job.id, True)
        app.jobs.set_trigger(job.id, JobTriggerType.RUNTIME_READY)
        shown = RuntimeConsole(app).execute(f"job precheck JOB{job.id} 30")[0]
        self.assertIn("Full review (procedure_experiment)", shown)

    async def test_vision_scope_is_per_job_and_preserves_other_health_checks(self):
        app, _ = self.build()
        console = RuntimeConsole(app)
        command = "job precheck JOB1 30 --ignore-vision-failures"
        self.assertIn("Vision failures: ignored", console.execute(command)[0])
        await app.start()
        app.observability.increment("vision_failures")
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(app.jobs.get_precheck(1)["baseline_run"], 1)
        await app.stop()
        app = await self.launch(False)
        console = RuntimeConsole(app)
        app.observability.increment("vision_failures")
        self.assertIn("Skip (unchanged", console.execute("job precheck JOB1")[0])
        app.observability.increment("camera_failures")
        self.assertIn("health_camera_failures", console.execute("job precheck JOB1")[0])
        for bad in ("30 extra", "off --ignore-vision-failures", "30 --ignore-vision-failures extra"):
            self.assertIn("Usage", console.execute("job precheck JOB1 " + bad)[0])
        self.assertEqual(app.jobs.get_precheck(1)["baseline_run"], 1)
        self.assertIn("require review", console.execute("job precheck JOB1 30")[0])
        self.assertIsNone(app.jobs.get_precheck(1)["baseline_run"])

    async def test_default_reports_vision_failure_during_review(self):
        app, _ = self.build()
        with self.assertLogs(level="WARNING") as logs:
            await app.start()
            app.observability.increment("vision_failures")
            for _ in range(20):
                await asyncio.sleep(0)
        self.assertIn("reason=health_vision_failures", str(logs.output))
        self.assertIsNone(app.jobs.get_precheck(1)["baseline_run"])

    async def test_existing_precheck_keeps_generation_and_strict_default(self):
        app = await self.launch(True)
        old = app.jobs.get_precheck(1)
        await app.stop()
        with sqlite3.connect(self.path) as db:
            db.execute("ALTER TABLE job_ready_prechecks DROP COLUMN ignore_vision_failures")
        db.close()
        app = await self.launch(False)
        policy = app.jobs.get_precheck(1)
        self.assertEqual(policy["ignore_vision_failures"], 0)
        self.assertEqual(policy["generation"], old["generation"])
        self.assertEqual(policy["baseline_run"], old["baseline_run"])
