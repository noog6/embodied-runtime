"""Offline Cog checks. No worker, systemd or SMS provider."""
import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from embodied_runtime.app import RobotApplication
from embodied_runtime.interaction import InteractionChannel
from embodied_runtime.jobs import JobRunStatus, SQLiteJobStore, motor_rocker, supervision as s
from embodied_runtime.jobs.notices import JobNotices, NoticeBook
from embodied_runtime.jobs.model import JobTriggerType
from embodied_runtime.tasks import TaskStatus
from embodied_runtime.state import LifecycleState, PowerCondition


class TestPolicy(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        jobs = SQLiteJobStore(Path(folder.name)/"jobs.sqlite3")
        self.addCleanup(jobs.close)
        self.motor = jobs.create_job(motor_rocker.NAME)
        self.big = jobs.create_job("Batch", "[compute] Offline analysis")
        self.small = jobs.create_job("Summary")
        self.now = datetime(2027, 1, 3, 9, tzinfo=UTC)
        self.platform = NS(captured_monotonic=time.monotonic(), load_averages=(1, 1, 1),
                           memory_available_bytes=4 * 1024**3)
        self.sink = NS(channel=InteractionChannel.REMOTE_TEXT, deliver=AsyncMock())
        self.app = NS(profile=NS(identifier="cog"), jobs=jobs, state=LifecycleState.RUNNING,
                      _aware_wall_clock=lambda: self.now, _monotonic=lambda: self.clock,
                      runtime_state=NS(platform=self.platform, power=NS(condition=None)),
                      _platform_monitor=NS(memory_pressure_active=False, thermal_warning_active=False,
                                           policy=NS(interval_seconds=30)),
                      _job_execution_contexts={}, _operator_message_sink=self.sink,
                      options=NS(initiative_messages_enabled=True),
                      _operator_delivery_routes=NS(resolve=lambda route: NS(sink=self.sink)))
        self.clock = 0
        self.book = self.app.job_notices = JobNotices(self.app)
        self.ctx = NS(job_id=self.motor.id, run_id=73, task_id="exact", rocker_check=None, rocker_reply_received=False,
                      active_work_task=Mock(), execution_state="working", simulation_authorized=False,
                      binding=NS(job=self.motor, run=NS(status=JobRunStatus.RUNNING)))
        self.sample = dict(status="observed", completed=25, total=100)

    def test_pressure_and_scope(self):
        with patch.object(s.os, "process_cpu_count", return_value=4):
            self.assertIsNone(s.block(self.app, self.big))
            self.platform.load_averages = (4, 3, 2)
            self.assertEqual(s.block(self.app, self.big), "cpu_saturated")
            self.platform.memory_available_bytes = 123
            self.assertEqual(s.block(self.app), "memory_reserve")
            self.platform.captured_monotonic -= 1000
            self.assertEqual(s.block(self.app), "capacity_unknown")
            self.app._platform_monitor.thermal_warning_active = True
            self.assertIsNone(s.block(self.app, self.small))
            self.assertEqual(s.block(self.app, self.big), "platform_pressure")
            self.app.profile.identifier = "mira"
            self.assertIsNone(s.block(self.app, self.big))

    def test_quiet_probe_prefers_storage_warning_and_resets(self):
        sample = dict(status="quiet", host_at_sample=dict(cpu_pct=91, disk_free_bytes=300))
        first = s.investigate(None, sample, 0)
        self.assertIn("storage", first.advice)
        self.assertIsNone(first.event)
        recovered = s.investigate(first, self.sample, 59)
        self.assertIsNone(s.investigate(recovered, sample, 70).event)
        self.assertIsNone(s.investigate(first, dict(status="unavailable"), 100).event)

    async def test_fair_schedule_and_recovery(self):
        app = self.app
        for job in (self.motor, self.big, self.small):
            app.jobs.set_schedule(job.id, "08:00", "UTC")
        app._offer_scheduled_retry = lambda *_: False
        app.job_admission_block = app._routine_block = lambda: None
        # Stop at the first admitted durable claim, before any work.
        app._start_job_occurrence = Mock(side_effect=LookupError)
        app._platform_monitor.memory_pressure_active = True
        with self.assertRaises(LookupError):
            await RobotApplication._offer_scheduled_job(app)
        self.assertEqual(app._start_job_occurrence.call_args.args[0], self.small)
        for job in (self.big, self.motor):
            self.assertIsNotNone(app.jobs.get_schedule(job.id).due_slot(self.now))
        app._platform_monitor.memory_pressure_active = False
        with patch.object(s.os, "process_cpu_count", return_value=4), self.assertRaises(LookupError):
            await RobotApplication._offer_scheduled_job(app)
        self.assertEqual(app._start_job_occurrence.call_args.args[0], self.big)
        self.assertFalse(app.jobs.list_runs(self.motor.id))

    def register(self, job, cadence="each"):
        return self.book.command(f"job notify JOB{job.id} rocker_watch sms {cadence} 12".split(), "console")

    async def observe(self):
        with patch.object(s.rocker_status, "snapshot", return_value=self.sample):
            s.poll(self.app)
            await asyncio.gather(*self.book.tasks)

    async def test_milestones_and_no_experiment_control(self):
        self.app._job_execution_contexts[73] = self.ctx
        self.assertEqual(s.block(self.app, self.big), "experiment_live")
        self.assertIn("Requires", self.register(self.small))
        await self.observe()
        self.sink.deliver.assert_not_awaited()
        self.register(self.motor)
        self.book.observe(power=NS(condition=PowerCondition.ATTENTION))
        for count in (26, 50, 52, 78, 78):
            self.sample["completed"] = count
            await self.observe()
        self.assertEqual(self.sink.deliver.await_count, 2)
        self.sample = dict(status="quiet")
        for self.clock in (30, 89, 90, 120, 180):
            await self.observe()
        self.assertEqual(self.sink.deliver.await_count, 3)
        self.assertIn("unconfirmed", self.sink.deliver.await_args.args[0].text)
        self.sample = dict(status="stale")
        for self.clock in (210, 270):
            await self.observe()
        self.assertEqual(self.sink.deliver.await_count, 4)
        self.assertFalse(self.ctx.active_work_task.mock_calls)
        self.assertFalse(self.app.jobs.list_runs(self.motor.id))

    async def test_recheck_before_submission(self):
        self.app._job_execution_contexts[73] = self.ctx
        notice = json.loads(self.register(self.motor))
        with patch.object(s.rocker_status, "snapshot", side_effect=[self.sample, {"status":"unavailable"}]):
            s.poll(self.app)
            await asyncio.gather(*self.book.tasks)
        self.sample["completed"] = 50
        with patch.object(s.rocker_status, "snapshot", return_value=self.sample):
            s.poll(self.app)
            self.ctx.task_id = "replacement"
            await asyncio.gather(*self.book.tasks)
            self.sample["completed"] = 75
            s.poll(self.app)
            self.book.command(["job", "unnotify", notice["id"]], "console")
            await asyncio.gather(*self.book.tasks)
        self.sink.deliver.assert_not_awaited()

    def test_upgrade_preserves_rocker_watch_on_power_trigger_change(self):
        db = self.book.book.db
        trigger = JobTriggerType.POWER_ATTENTION_REQUIRED
        self.app.jobs.set_trigger(self.motor.id, trigger)
        notice = json.loads(self.register(self.motor))
        db.execute("DROP TRIGGER notice_trigger_DELETE")
        db.execute("""CREATE TRIGGER notice_trigger_DELETE AFTER DELETE ON job_triggers
                    BEGIN UPDATE job_notices SET status='revoked'
                    WHERE job_id=OLD.job_id AND kind!='completed' AND status='active'; END""")
        NoticeBook(db)
        NoticeBook(db)
        self.app.jobs.remove_trigger(self.motor.id, trigger)
        self.assertEqual(self.book.current(self.motor.id)[0]["id"], notice["id"])

    def test_task_pause_cannot_interrupt_motor_order(self):
        self.ctx.binding.task = NS(id="exact", status=TaskStatus.RUNNING)
        self.app._job_execution_contexts[73] = self.ctx
        self.app._current_task_binding = NS(task=self.ctx.binding.task)
        self.app._validate_current_task_binding = Mock()
        with self.assertRaisesRegex(RuntimeError, "cannot be checkpointed"):
            RobotApplication.pause_task(self.app)
        self.assertFalse(self.ctx.active_work_task.mock_calls)

    async def test_reply_suppresses_queued_alert_before_assessment(self):
        self.app._job_execution_contexts[73] = self.ctx
        self.register(self.motor)
        with patch.object(s.rocker_status, "snapshot", return_value=self.sample) as read:
            s.poll(self.app)
            self.ctx.rocker_reply_received = True
            await asyncio.gather(*self.book.tasks)
            s.poll(self.app)
            read.assert_called_once()
        self.sink.deliver.assert_not_awaited()

    async def test_once_and_terminal(self):
        self.app._job_execution_contexts[73] = self.ctx
        self.register(self.motor, "once")
        await self.observe()
        self.sample["completed"] = 50
        await self.observe()
        self.register(self.motor)
        self.ctx.binding.run.status = JobRunStatus.COMPLETED
        self.sample["completed"] = 75
        await self.observe()
        self.sink.deliver.assert_awaited_once()
