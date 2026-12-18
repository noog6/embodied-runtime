"""Offline admission tests against the persistent provider ledger."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cli import parse_launch_arguments
from embodied_runtime.config import ConfigurationError, load_runtime_config
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.expenditure import Attribution, Ledger
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobTriggerType, SQLiteJobStore
from embodied_runtime.observability import RunObservability
from embodied_runtime.profile import RobotProfile
from tests.test_job_execution import JobBackend, Platform


class RuntimeAllowanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.now = datetime(2026, 12, 18, 4, 59, tzinfo=UTC)
        self.ledger = self.open_ledger()

    def open_ledger(self, agent="test"):
        ledger = Ledger(self.root / "cost.db", agent=agent, session="R1",
                        timezone="America/Toronto", clock=lambda: self.now)
        self.addCleanup(ledger.close)
        return ledger

    def build(self, limit="0.25"):
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, daily_usd=Decimal(limit)),
            platform_provider=Platform(), cognition_backend=JobBackend("completed"),
            job_store=SQLiteJobStore(self.root / "jobs.db"),
            observability=RunObservability(ledger=self.ledger), wall_clock=lambda: self.now)
        self.addAsyncCleanup(app.stop)
        return app

    def charge(self, amount, origin="operator"):
        self.ledger.record(role="cognition", provider="test", model="fake", stage="initial",
                           status="completed", duration_ms=1, pricing="test", basis="reported",
                           scope=Attribution(origin), amount=Decimal(amount) if amount else None)

    def test_configuration(self):
        path = self.root / "config.toml"
        for raw in ('"0.25"', '0.25', '0'):
            path.write_text(f"[runtime]\ndaily_usd = {raw}\n")
            _, args, launch = parse_launch_arguments(["--config", str(path)])
            self.assertEqual(args.daily_usd, Decimal(raw.strip('"')))
            self.assertEqual(launch.daily_usd, args.daily_usd)
        for raw in ('true', '-1', 'nan', 'inf', '"oops"'):
            path.write_text(f"[runtime]\ndaily_usd = {raw}\n")
            with self.assertRaises(ConfigurationError):
                load_runtime_config(path)

    async def test_exact_threshold_across_origins_sessions_and_local_midnight(self):
        self.charge("0.10")
        self.ledger = self.open_ledger()
        app = self.build()
        self.assertIsNone(app._routine_block())
        self.charge("0.15", "simulation")
        report = json.loads(RuntimeConsole(app).execute("cost budget")[0])
        self.assertEqual(report["known_usd"], "0.250000")
        self.assertEqual(report["routine_blocked"], "daily_usd_reached")
        self.assertTrue(report["cost_complete"])
        self.assertEqual(self.open_ledger("other").daily_usage()["known_usd"], "0.000000")
        self.now += timedelta(minutes=1)
        self.assertIsNone(app._routine_block())

    async def test_unpriced_and_missing_ledger_only_block_when_enabled(self):
        app = self.build()
        self.charge(None)
        self.assertEqual(app._routine_block(), "unpriced_calls")
        self.ledger.missed = 1
        self.assertEqual(app._routine_block(), "ledger_incomplete")
        app.observability.ledger = None
        self.assertEqual(app._routine_block(), "ledger_unavailable")
        app.options = replace(app.options, daily_usd=None)
        self.assertIsNone(app._routine_block())

    async def test_block_before_run_creation_preserves_direct_requests_and_power(self):
        app = self.build("0")
        job = app.jobs.create_job("Review")
        app.jobs.set_trigger(job.id, JobTriggerType.RUNTIME_READY)
        await app.start()
        self.assertFalse(app.jobs.list_runs(job.id))
        with self.assertRaisesRegex(RuntimeError, "daily_usd_reached"):
            app.start_job_run(job.id)
        self.assertTrue(await app.handle_operator_utterance("Hello"))
        app.jobs.set_trigger(job.id, JobTriggerType.POWER_ATTENTION_REQUIRED)
        self.assertTrue(await app._activate_triggered_jobs(JobTriggerType.POWER_ATTENTION_REQUIRED))
        for _ in range(20):
            await asyncio.sleep(0)
        self.assertEqual(len(app.jobs.list_runs(job.id)), 1)

    async def test_schedule_defers_and_manual_work_rechecks_after_start(self):
        app = self.build()
        job = app.jobs.create_job("Review")
        await app.start()
        binding = app.start_job_run(job.id)
        self.charge("0.25")
        with self.assertRaisesRegex(RuntimeError, "daily_usd_reached"):
            await app.work_job_run_once(binding.run.id)
        self.assertEqual(app.job_work_slots_occupied, 0)
        other = app.jobs.create_job("Scheduled")
        app.jobs.set_schedule(other.id, "00:00", "UTC")
        with self.assertLogs(level="INFO") as logs:
            await app._offer_scheduled_job()
        self.assertIn("daily_usd_reached", str(logs.output))
        self.assertFalse(app.jobs.list_runs(other.id))
