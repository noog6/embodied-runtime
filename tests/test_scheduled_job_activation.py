import asyncio
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition import CognitionError, CognitionToolCall
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobContinuationState, JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from embodied_runtime.tasks import Task
from tests.test_job_continuation import SequencedBackend
from tests.test_job_readiness import ReadinessBackend
from tests.test_job_execution import BlockingBackend, JobBackend, Platform


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


class ScheduledJobActivationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "jobs.sqlite3"
        self.store = SQLiteJobStore(self.path)
        self.clock = MutableClock(datetime.fromisoformat("2026-09-21T01:59:00-04:00"))

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        self.temp.cleanup()

    def app(self, backend=None, *, store=None, auto_continue=False):
        return RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(
                initiative_enabled=True, initiative_goal_closure_enabled=True,
                jobs_auto_continue=auto_continue, jobs_max_auto_steps=3,
            ),
            platform_provider=Platform(), cognition_backend=backend,
            job_store=store or self.store, timezone_name="America/Toronto",
            wall_clock=self.clock,
        )

    async def settle_work(self, app):
        task = app._active_job_work_task
        self.assertIsNotNone(task)
        await task

    async def test_not_due_then_exactly_due(self):
        backend = JobBackend("completed")
        job = self.store.create_job("Due")
        self.store.set_schedule(job.id, "02:00", "America/Toronto")
        app = self.app(backend)
        await app.start()
        await app._offer_scheduled_job()
        self.assertEqual(self.store.list_runs(job.id), ())
        self.assertIsNone(app.current_task)
        self.assertEqual(backend.requests, [])
        self.clock.value = datetime.fromisoformat("2026-09-21T02:00:00-04:00")
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.assertEqual(len(self.store.list_runs(job.id)), 1)
        self.assertIs(self.store.list_runs(job.id)[0].status, JobRunStatus.COMPLETED)
        await app.stop()

    async def test_waiting_occurrence_releases_slot_and_retains_busy_event_wake(self):
        backend = ReadinessBackend((
            {"disposition": "continue", "summary": "wait for recovery",
             "readiness": "wait_for_event", "delay_seconds": None,
             "event_type": "power_recovered"},
            {"disposition": "completed", "summary": "daily done",
             "readiness": None, "delay_seconds": None, "event_type": None},
            {"disposition": "completed", "summary": "power restored",
             "readiness": None, "delay_seconds": None, "event_type": None},
        ))
        waiting = self.store.create_job("Power stewardship")
        daily = self.store.create_job("Daily")
        self.store.set_schedule(daily.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app(backend, auto_continue=True)
        await app.start()
        original = app.start_job_run(waiting.id)
        await app.work_current_job_once()
        self.assertIsNotNone(app._parked_job_run)
        self.assertIsNone(app._current_job_run)

        await app._offer_scheduled_job()
        active = app._active_job_work_task
        self.assertIsNotNone(active)
        await app._on_power_recovered(type("Recovery", (), {
            "timestamp_ns": app.job_continuation.event_armed_after_ns + 1,
            "battery_voltage_v": 7.7,
        })())
        self.assertTrue(app.job_continuation.event_satisfied)
        await active
        self.assertEqual(len(self.store.list_runs(waiting.id)), 1)

        app._offer_job_continuation()
        await app._active_job_work_task
        self.assertIs(self.store.get_run(original.run.id).status,
                      JobRunStatus.COMPLETED)
        self.assertEqual(len(self.store.list_runs(waiting.id)), 1)
        await app.stop()

    async def test_two_dormant_waits_remain_context_local(self):
        backend = ReadinessBackend((
            {"disposition": "continue", "summary": "A waits",
             "readiness": "wait_for_event", "delay_seconds": None,
             "event_type": "power_recovered"},
            {"disposition": "continue", "summary": "B also waits",
             "readiness": "wait_for_operator", "delay_seconds": None,
             "event_type": None},
            {"disposition": "completed", "summary": "A recovered",
             "readiness": None, "delay_seconds": None, "event_type": None},
        ))
        job_a = self.store.create_job("Power stewardship")
        job_b = self.store.create_job("Daily waits")
        self.store.set_schedule(job_b.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app(backend, auto_continue=True)
        await app.start()
        original = app.start_job_run(job_a.id)
        await app.work_current_job_once()
        original_continuation = app.job_continuation

        await app._offer_scheduled_job()
        await app._active_job_work_task
        run_b = self.store.list_runs(job_b.id)[0]
        self.assertIs(run_b.status, JobRunStatus.RUNNING)
        contexts = {context.run_id: context for context in app.job_execution_contexts}
        self.assertIs(contexts[original.run.id].continuation, original_continuation)
        self.assertEqual(contexts[run_b.id].continuation.last_summary, "B also waits")
        self.assertTrue(all(context.execution_state == "parked"
                            for context in contexts.values()))
        self.assertIsNone(app._parked_job_run)
        self.assertIsNone(app._current_job_run)

        await app._on_power_recovered(type("Recovery", (), {
            "timestamp_ns": original_continuation.event_armed_after_ns + 1,
            "battery_voltage_v": 7.7,
        })())
        await app._active_job_work_task
        self.assertIs(self.store.get_run(original.run.id).status,
                      JobRunStatus.COMPLETED)
        self.assertEqual(len(self.store.list_runs(job_a.id)), 1)
        await app.stop()

    async def test_catch_up_is_once_and_does_not_backfill(self):
        backend = JobBackend("completed")
        job = self.store.create_job("Catch up")
        self.store.set_schedule(job.id, "02:00", "America/Toronto")
        # An old marker represents arbitrarily many missed days.
        self.store.create_scheduled_run(job.id, "2026-09-17")
        self.clock.value = datetime.fromisoformat("2026-09-21T08:00:00-04:00")
        app = self.app(backend)
        await app.start()
        await app._offer_scheduled_job()
        await self.settle_work(app)  # immediate startup offer
        await app._offer_scheduled_job()
        self.assertEqual(len(self.store.list_runs(job.id)), 2)
        self.assertEqual(self.store.get_schedule(job.id).last_started_local_date,
                         "2026-09-21")
        await app.stop()

    async def test_disabled_first_does_not_starve_second(self):
        schedule_disabled = self.store.create_job("Schedule disabled")
        job_disabled = self.store.create_job("Job disabled", enabled=False)
        eligible = self.store.create_job("Eligible")
        self.store.set_schedule(schedule_disabled.id, "00:30", "America/Toronto",
                                enabled=False)
        self.store.set_schedule(job_disabled.id, "01:00", "America/Toronto")
        self.store.set_schedule(eligible.id, "02:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app(JobBackend("completed"))
        await app.start()
        await app._offer_scheduled_job()
        await self.settle_work(app)
        for skipped in (schedule_disabled, job_disabled):
            self.assertEqual(self.store.list_runs(skipped.id), ())
            self.assertIsNone(self.store.get_schedule(skipped.id).last_started_local_date)
        self.assertEqual(len(self.store.list_runs(eligible.id)), 1)
        await app.stop()

    async def test_global_blocker_consumes_neither_then_starts_only_earliest(self):
        jobs = [self.store.create_job(name) for name in ("First", "Second")]
        for hour, job in enumerate(jobs, 1):
            self.store.set_schedule(job.id, f"0{hour}:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app(JobBackend("completed"))
        app.episode_coordinator._operator_waiters = 1
        await app.start()
        await asyncio.sleep(0)
        self.assertTrue(all(not self.store.list_runs(job.id) for job in jobs))
        self.assertTrue(all(self.store.get_schedule(job.id).last_started_local_date is None
                            for job in jobs))
        app.episode_coordinator._operator_waiters = 0
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.assertEqual(len(self.store.list_runs(jobs[0].id)), 1)
        self.assertEqual(self.store.list_runs(jobs[1].id), ())
        await app.stop()

    async def test_passive_goal_and_its_timer_survive_scheduled_work(self):
        job = self.store.create_job("Surroundings")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        app = self.app(JobBackend("completed"))
        await app.start()
        try:
            goal = app.set_goal("Send a power alert")
            timer = app.temporal.schedule(600, "Check back", goal)
            await app._offer_scheduled_job()
            await self.settle_work(app)
            self.assertIs(app.active_goal, goal)
            self.assertIs(app.temporal.pending, timer)
            await app._offer_scheduled_job()
            run, = self.store.list_runs(job.id)
            self.assertIs(run.status, JobRunStatus.COMPLETED)
        finally:
            await app.stop()

    async def test_standalone_task_and_general_attention_defer_without_claim(self):
        job = self.store.create_job("Due")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        app = self.app(JobBackend("completed"))
        await app.start()
        try:
            task = app.start_task(Task("private task text"))
            for paused in (False, True):
                if paused:
                    app.pause_task()
                with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
                    await app._offer_scheduled_job()
                line = next(x for x in logs.output if "activation=deferred" in x)
                self.assertIn(f"blocker_id={task.id}", line)
                self.assertIn("age_s=", line)
                self.assertIn("release=task_terminal", line)
                self.assertNotIn("private task text", line)
            app.stop_task()
            goal = app.set_goal("private goal text")
            episode = app.episode_coordinator.try_start("test", "test", "private", goal.id)
            with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
                await app._offer_scheduled_job()
            self.assertIn(f"blocker_id=E{episode.id}", str(logs.output))
            self.assertIsNone(self.store.get_schedule(job.id).last_started_local_date)
            self.assertEqual(self.store.list_runs(job.id), ())
            app.episode_coordinator.close(episode, "handled")
            await app._offer_scheduled_job()
            await self.settle_work(app)
            self.assertIs(app.active_goal, goal)
        finally:
            await app.stop()

    async def test_full_capacity_preserves_due_slot_with_passive_goal(self):
        backend = BlockingBackend()
        app = self.app(backend)
        await app.start()
        try:
            goal = app.set_goal("Observe")
            first = self.store.create_job("First")
            due = self.store.create_job("Second")
            self.store.set_schedule(first.id, "01:00", "America/Toronto")
            self.store.set_schedule(due.id, "01:15", "America/Toronto")
            await app._offer_scheduled_job()
            await asyncio.wait_for(backend.started.wait(), 2)
            await app._offer_scheduled_job()
            self.assertEqual(self.store.list_runs(due.id), ())
            self.assertIsNone(self.store.get_schedule(due.id).last_started_local_date)
            self.assertTrue(app._goal_is_live(goal))
        finally:
            await app.stop()

    async def test_unrelated_context_does_not_globally_defer_due_schedule(self):
        current = self.store.create_job("Current")
        due = self.store.create_job("Due")
        app = self.app(JobBackend())
        await app.start()
        app.start_job_run(current.id)
        self.store.set_schedule(due.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        await app._offer_scheduled_job()
        run, = self.store.list_runs(due.id)
        self.assertIs(run.status, JobRunStatus.RUNNING)
        self.assertEqual(self.store.get_schedule(due.id).last_started_local_date,
                         "2026-09-21")
        await app._context_for_run(run.id).active_work_task
        await app.stop()

    async def test_cognition_unavailable_does_not_consume_date(self):
        job = self.store.create_job("Wait for cognition")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app()
        await app.start()
        await app._offer_scheduled_job()
        self.assertEqual(self.store.list_runs(job.id), ())
        self.assertIsNone(self.store.get_schedule(job.id).last_started_local_date)
        self.assertIsNone(app.current_task)
        self.assertIsNone(app.active_goal)
        await app.stop()
        reopened = SQLiteJobStore(self.path)
        app = self.app(JobBackend("completed"), store=reopened)
        await app.start()
        with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
            await app._offer_scheduled_job()
            await self.settle_work(app)
        self.assertTrue(any("work=started source=scheduled" in line
                            for line in logs.output))
        self.assertEqual(len(reopened.list_runs(job.id)), 1)
        await app.stop()

    async def test_scheduled_manual_resume_has_evidence_without_automatic_grant(self):
        job = self.store.create_job("Nightly review")
        self.store.set_schedule(job.id, "02:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        backend = SequencedBackend(("continue", "completed"))
        app = self.app(backend, auto_continue=False)
        await app.start()
        try:
            await app._offer_scheduled_job()
            await self.settle_work(app)
            run, = self.store.list_runs(job.id)
            self.assertIs(run.status, JobRunStatus.RUNNING)
            self.assertIsNone(app.job_continuation)
            self.assertFalse(app.last_job_episode(run)["auto_continue_enabled"])
            await app._offer_scheduled_job()
            self.assertIsNone(app._active_job_work_task)
            self.assertEqual(len(backend.requests), 2)
            await app.work_job_run_once(run.id)
            self.assertIn("bounded result", backend.requests[2][1])
            self.assertEqual(len(self.store.list_runs(job.id)), 1)
            self.assertIs(self.store.get_run(run.id).status, JobRunStatus.COMPLETED)
        finally:
            await app.stop()

    async def test_scheduled_completion_and_phase_four_handoff(self):
        job = self.store.create_job("Continue once")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        backend = SequencedBackend(("continue", "completed"))
        app = self.app(backend, auto_continue=True)
        await app.start()
        with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
            await app._offer_scheduled_job()
            await self.settle_work(app)
        self.assertTrue(any("work=started source=scheduled" in line
                            for line in logs.output))
        self.assertTrue(any("continuation=armed" in line and "source=scheduled" in line
                            for line in logs.output))
        self.assertIs(self.store.list_runs(job.id)[0].status, JobRunStatus.RUNNING)
        self.assertIs(app.job_continuation.state, JobContinuationState.ARMED)
        self.assertEqual(app.job_continuation.automatic_steps_remaining, 3)
        self.assertNotIn("Previous bounded Job work", backend.requests[0][1])
        app._offer_job_continuation()
        await self.settle_work(app)
        self.assertEqual(backend.requests[2][1].count("Previous bounded Job work"), 1)
        self.assertIn("bounded result", backend.requests[2][1])
        self.assertIs(self.store.list_runs(job.id)[0].status, JobRunStatus.COMPLETED)
        self.assertIsNone(app.job_continuation)
        await app.stop()

    async def failed_start(self, failures=1, *, tool=False, category="connection"):
        class FlakyBackend(JobBackend):
            calls = 0

            async def respond(self, *args, **kwargs):
                self.calls += 1
                if self.calls <= failures:
                    if tool:
                        await kwargs["tool_executor"](CognitionToolCall("inspect_self", "{}"))
                    raise CognitionError("sensitive details", category=category)
                return await super().respond(*args, **kwargs)

        job = self.store.create_job("Hourly")
        self.store.set_schedule(job.id, None, "America/Toronto", cadence="hourly", minute=45)
        backend = FlakyBackend("completed")
        app = self.app(backend)
        self.elapsed = MutableClock(0)
        app._monotonic = self.elapsed
        await app.start()
        self.addAsyncCleanup(app.stop)
        await app._offer_scheduled_job()
        await self.settle_work(app)
        return app, backend, self.store.list_runs(job.id)[0]

    async def test_retry_reuses_occurrence_and_releases_capacity(self):
        app, backend, run = await self.failed_start()
        execution = app.job_run_execution(run)
        self.assertEqual(execution["wait_reason"], "scheduled_retry")
        self.assertEqual(execution["retry"]["delay_remaining_seconds"], 30)
        self.assertEqual(app.job_work_slots_occupied, 0)
        self.elapsed.value = 29
        await app._offer_scheduled_job()
        self.assertIsNone(app._active_job_work_task)
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.assertEqual(backend.calls, 3)  # failure, successful work, outcome
        self.assertIs(self.store.get_run(run.id).status, JobRunStatus.COMPLETED)
        self.assertEqual(len(self.store.list_runs(run.job_id)), 1)

    async def test_exhaustion_unblocks_next_hour(self):
        app, backend, run = await self.failed_start(3, category="timeout")
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.elapsed.value = 89
        await app._offer_scheduled_job()
        self.assertIsNone(app._active_job_work_task)
        self.elapsed.value = 90
        await app._offer_scheduled_job()
        await self.settle_work(app)
        failed = self.store.get_run(run.id)
        self.assertIs(failed.status, JobRunStatus.FAILED)
        self.assertIn("attempts=3, exhausted", failed.error_summary)
        self.assertIsNone(app.current_job_run)
        await app._offer_scheduled_job()
        self.assertIsNone(app._active_job_work_task)
        self.clock.value = datetime.fromisoformat("2026-09-21T02:45:00-04:00")
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.assertEqual(len(self.store.list_runs(run.job_id)), 2)
        self.assertEqual(backend.calls, 5)

    async def test_budget_block_expires_without_another_call(self):
        app, backend, run = await self.failed_start(category="rate_limit")
        app._routine_block = lambda: "budget"
        for elapsed in (30, 300):
            self.elapsed.value = elapsed
            await app._offer_scheduled_job()
            self.assertIsNone(app._active_job_work_task)
        self.assertIn("expired", self.store.get_run(run.id).error_summary)
        self.assertEqual(backend.calls, 1)

    async def test_removed_schedule_revokes_retry(self):
        app, backend, run = await self.failed_start()
        self.store.remove_schedule(run.job_id)
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        self.assertIn("stale", self.store.get_run(run.id).error_summary)
        self.assertEqual(backend.calls, 1)

    async def test_operator_stop_supersedes_retry(self):
        app, backend, run = await self.failed_start()
        await app.finish_job_run_by_id(run.id, JobRunStatus.STOPPED)
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        self.assertEqual(backend.calls, 1)
        self.assertIs(self.store.get_run(run.id).status, JobRunStatus.STOPPED)

    async def test_never_replay_after_tool_attempt(self):
        app, backend, run = await self.failed_start(tool=True)
        self.assertIs(run.status, JobRunStatus.FAILED)
        self.assertIn("tool_attempted", run.error_summary)
        self.assertNotIn("sensitive", run.error_summary)
        self.assertEqual(backend.calls, 1)

    async def test_permanent_failure_is_terminal(self):
        app, backend, run = await self.failed_start(category="authentication")
        self.assertIs(run.status, JobRunStatus.FAILED)
        self.assertIn("authentication", run.error_summary)
        self.assertNotIn("sensitive", run.error_summary)
        self.assertEqual(backend.calls, 1)

    async def test_manual_work_takes_over_pending_retry(self):
        app, backend, run = await self.failed_start()
        await app.work_job_run_once(run.id)
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        self.assertIsNone(app._active_job_work_task)
        self.assertIs(self.store.get_run(run.id).status, JobRunStatus.COMPLETED)
        self.assertEqual(backend.calls, 3)

    async def test_new_hour_supersedes_retry(self):
        app, backend, run = await self.failed_start()
        self.clock.value = datetime.fromisoformat("2026-09-21T02:45:00-04:00")
        self.elapsed.value = 30
        await app._offer_scheduled_job()
        await self.settle_work(app)
        self.assertIn("stale", self.store.get_run(run.id).error_summary)
        self.assertEqual(len(self.store.list_runs(run.job_id)), 2)
        self.assertEqual(backend.calls, 3)

    async def test_lost_attention_after_claim_does_not_strand_run(self):
        job = self.store.create_job("Due")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        app = self.app(JobBackend())
        app._try_start_job_work_episode = lambda *args: None
        await app.start()
        self.addAsyncCleanup(app.stop)
        await app._offer_scheduled_job()
        run, = self.store.list_runs(job.id)
        self.assertIs(run.status, JobRunStatus.FAILED)
        self.assertIn("attention_busy", run.error_summary)
        self.assertIsNone(app.current_job_run)

    async def test_provider_failure_consumes_date_without_scheduler_retry(self):
        class FailingBackend(JobBackend):
            async def respond(self, *args, **kwargs):
                self.requests.append(args)
                raise RuntimeError("provider failed")

        job = self.store.create_job("Fail once")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        app = self.app(FailingBackend())
        await app.start()
        await app._offer_scheduled_job()
        await self.settle_work(app)
        await app._offer_scheduled_job()
        self.assertEqual(len(self.store.list_runs(job.id)), 1)
        self.assertEqual(self.store.get_schedule(job.id).last_started_local_date,
                         "2026-09-21")
        await app.stop()

    async def test_shutdown_interrupts_scheduled_work_without_same_day_retry(self):
        job = self.store.create_job("Blocking")
        self.store.set_schedule(job.id, "01:00", "America/Toronto")
        self.clock.value = datetime.fromisoformat("2026-09-21T03:00:00-04:00")
        backend = BlockingBackend()
        app = self.app(backend)
        await app.start()
        await backend.started.wait()
        await app.stop()
        self.assertFalse(app.scheduled_job_controller.running)
        self.assertIsNone(app.current_job_run)
        reopened = SQLiteJobStore(self.path)
        self.assertIs(reopened.list_runs(job.id)[0].status, JobRunStatus.INTERRUPTED)
        app = self.app(JobBackend("completed"), store=reopened)
        await app.start()
        self.assertIsNone(app.current_job_run)
        self.assertIsNone(app.current_task)
        await app._offer_scheduled_job()
        self.assertEqual(len(reopened.list_runs(job.id)), 1)
        self.assertIsNone(app.current_job_run)
        await app.stop()


if __name__ == "__main__":
    unittest.main()
