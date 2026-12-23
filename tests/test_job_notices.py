import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.interaction import (
    InteractionChannel, OperatorDeliveryDestination, OperatorDeliveryRoute,
    OperatorDeliveryRouteCatalog, OperatorMessageSink,
)
from embodied_runtime.jobs import JobRunStatus, JobTriggerType, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_job_execution import Platform
from tests.test_power_job_activation import BatteryHardware


class SMS(OperatorMessageSink):
    channel = InteractionChannel.REMOTE_TEXT

    def __init__(self):
        self.sent = []
        self.fail = False

    async def deliver(self, message):
        self.sent.append(message.text)
        if self.fail:
            raise RuntimeError("uncertain submission")


class JobNoticeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobs.db"
        self.now = datetime(2026, 12, 23, tzinfo=UTC)
        self.hardware = BatteryHardware(8.0)
        self.sms = SMS()
        await self.boot()
        self.job = self.store.create_job("Power")
        self.store.set_trigger(1, JobTriggerType.POWER_ATTENTION_REQUIRED)
        self.store.create_job("Factory")

    async def boot(self, agent="mira", enabled=True):
        self.store = SQLiteJobStore(self.path)
        self.app = RobotApplication(
            RobotProfile(agent, agent.title()), self.hardware,
            ApplicationOptions(initiative_enabled=True, initiative_messages_enabled=enabled),
            job_store=self.store, platform_provider=Platform(), operator_message_sink=self.sms,
            operator_delivery_routes=OperatorDeliveryRouteCatalog((OperatorDeliveryRoute(
                OperatorDeliveryDestination("sms", self.sms.channel, "Operator SMS"), self.sms),)),
            wall_clock=lambda: self.now)
        self.addAsyncCleanup(self.app.stop)
        await self.app.start()
        self.console = RuntimeConsole(self.app)

    def command(self, words):
        return self.console.execute("job " + words)[0].split("\nRequest:")[0]

    def notices(self, job=1):
        return json.loads(self.command(f"notices JOB{job}"))

    def attach(self, words="JOB1 power_attention_required sms once 24"):
        return json.loads(self.command("notify " + words))

    async def drain(self):
        await asyncio.gather(*self.app.job_notices.tasks)

    async def sample(self, voltage):
        self.hardware.voltage = voltage
        await self.app._power_monitor.sample_once()
        await self.drain()

    async def test_power_once_and_deduplication(self):
        first = self.attach()
        self.assertTrue(first["source"].startswith("console:REQ"))
        self.assertEqual(self.attach(), first)
        self.assertIn("Conflicting", self.command("notify JOB1 power_attention_required sms each 12"))
        self.assertIsNone(self.app.active_goal)
        await self.sample(7.4)
        await self.sample(7.3)
        await self.sample(7.7)
        await self.sample(7.1)
        self.assertEqual(self.sms.sent, ["JOB1 power requires attention. Battery reading 7.400 V."])
        row, = self.notices()
        self.assertEqual(row["status"], "consumed")
        self.assertEqual(row["receipts"][0]["result"], "accepted")
        self.assertEqual(self.store.get_job(1), self.job)

    async def test_recurring_restart_hysteresis_and_cancel(self):
        self.attach("JOB1 power_attention_required sms each 24")
        await self.sample(7.3)
        await self.app.stop()
        self.hardware.voltage = 7.6
        await self.boot()
        await self.sample(7.2)
        self.assertEqual(len(self.sms.sent), 1)
        await self.sample(7.7)
        await self.sample(7.2)
        self.assertEqual(len(self.sms.sent), 2)
        self.assertEqual(json.loads(self.command("unnotify N1"))["cancelled"], "N1")
        await self.sample(8)
        await self.sample(7.2)
        self.assertEqual(len(self.sms.sent), 2)
        self.assertTrue(self.store.get_job(1).enabled)
        self.assertTrue(self.store.get_trigger(1, JobTriggerType.POWER_ATTENTION_REQUIRED).enabled)

    async def test_recovery_before_dispatch_preserves_one_shot(self):
        self.attach()
        with patch.object(self.hardware, "read_battery_voltage_v", side_effect=[7.2, 7.8]):
            await self.app._power_monitor.sample_once()
            await self.drain()
        row, = self.notices()
        self.assertEqual(row["status"], "active")
        self.assertEqual(row["receipts"][0]["result"], "superseded")
        self.assertFalse(self.sms.sent)
        await self.sample(7.8)
        await self.sample(7.3)
        self.assertEqual(len(self.sms.sent), 1)

    async def test_recovery_only_after_attention(self):
        self.attach("JOB1 power_recovered sms each 4")
        for voltage in (8, 7.4, 7.6, 7.7, 7.9):
            await self.sample(voltage)
        self.assertEqual(self.sms.sent, ["JOB1 power recovered. Battery reading 7.700 V."])

    def finish(self, status=JobRunStatus.COMPLETED):
        self.app.start_job_run(2)
        return self.app.finish_job_run(status, "Private output").run

    async def test_cog_completion_is_run_scoped(self):
        await self.app.stop()
        await self.boot("cog")
        self.attach("JOB2 completed sms each 48")
        self.finish(JobRunStatus.FAILED)
        self.finish(JobRunStatus.STOPPED)
        run = self.finish()
        self.app.job_notices.observe(completed=run)
        self.finish()
        await self.drain()
        self.assertEqual(self.sms.sent, ["JOB2 RUN3 completed.", "JOB2 RUN4 completed."])
        self.assertEqual(len(self.notices(2)[0]["receipts"]), 2)

    async def test_disabled_and_revoked_authority(self):
        self.attach()
        self.store.remove_trigger(1, JobTriggerType.POWER_ATTENTION_REQUIRED)
        self.store.set_trigger(1, JobTriggerType.POWER_ATTENTION_REQUIRED)
        self.assertEqual(self.notices()[0]["status"], "revoked")
        self.attach("JOB2 completed sms each 1")
        self.finish()
        self.store.set_job_enabled(2, False)
        self.store.set_job_enabled(2, True)
        await self.drain()
        self.assertFalse(self.sms.sent)
        self.assertEqual(self.notices(2)[0]["status"], "revoked")

    async def test_cancel_and_expiry_at_dispatch(self):
        self.attach("JOB2 completed sms once 1")
        self.finish()
        self.command("unnotify N1")
        await self.drain()
        self.attach("JOB2 completed sms once 1")
        self.finish()
        self.now += timedelta(hours=1)
        await self.drain()
        self.assertFalse(self.sms.sent)
        self.assertEqual([r["status"] for r in self.notices(2)], ["expired", "cancelled"])

    async def test_unconfirmed_submission_never_replayed(self):
        self.attach("JOB2 completed sms once 1")
        self.sms.fail = True
        self.finish()
        await self.drain()
        await self.app.stop()
        await self.boot()
        self.finish()
        await self.drain()
        self.assertEqual(len(self.sms.sent), 1)
        self.assertEqual(self.notices(2)[0]["receipts"][0]["result"], "submission_unconfirmed")

    async def test_no_route_no_permission_or_invalid_request(self):
        for spec in ("JOB2 power_attention_required sms once 1", "JOB2 completed console once 1",
                     "JOB1 power_recovered sms once 0", "JOB2 completed sms each 169",
                     "JOB2 completed sms each 10 recipient", "JOB1 gain sms each 1"):
            self.assertTrue(self.command("notify " + spec).startswith("Notice:"))
        self.attach("JOB2 completed sms once 1")
        self.finish()
        self.app._operator_delivery_routes = OperatorDeliveryRouteCatalog()
        await self.drain()
        self.assertEqual(self.notices(2)[0]["receipts"][0]["result"], "unavailable")
        self.assertFalse(self.sms.sent)
        self.assertIn("unavailable", self.command("notify JOB2 completed sms once 1"))
        await self.app.stop()
        await self.boot(enabled=False)
        self.assertIn("unavailable", self.command("notify JOB2 completed sms once 1"))

    async def test_exact_catalog_and_job_context(self):
        self.attach()
        call = CognitionToolCall("inspect_job_catalog", '{"job_id":1,"after_job_id":null}')
        result = json.loads(self.app._execute_catalog_inspection(call).output)
        job, = result["jobs"]
        self.assertEqual(job["active_sms_notices"][0]["id"], "N1")
        self.assertEqual(job["power_policy"]["attention_voltage_v"], 7.4)
        self.app.start_job_run(1)
        self.assertIn("Runtime-managed SMS", " ".join(self.app._job_context_sections()))

    async def test_parent_redefinition_revokes_queued_send(self):
        self.attach("JOB2 completed sms each 24")
        self.finish()
        self.store.update_job_definition(2, description="Changed responsibility")
        await self.drain()
        self.assertFalse(self.sms.sent)
        self.assertEqual(self.notices(2)[0]["status"], "revoked")

    async def test_shutdown_during_submission_never_replays(self):
        started = asyncio.Event()

        async def block(message):
            started.set()
            await asyncio.Event().wait()

        self.attach("JOB2 completed sms once 24")
        with patch.object(self.sms, "deliver", block):
            self.finish()
            await asyncio.wait_for(started.wait(), 2)
            await self.app.stop()
        await self.boot()
        self.finish()
        await self.drain()
        self.assertFalse(self.sms.sent)
        row, = self.notices(2)
        self.assertEqual(row["status"], "consumed")
        self.assertEqual(row["receipts"][0]["result"], "submission_unconfirmed")
