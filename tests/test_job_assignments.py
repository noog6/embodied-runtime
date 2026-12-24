import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.cognition.base import CognitionToolCall
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_job_execution import JobBackend, Platform


class Planner(JobBackend):
    def __init__(self):
        super().__init__()
        self.answers = ['{"create":"Compare designs"}', '{"report":"Use the smaller design."}']

    async def respond(self, message, *, instructions=None, tools=(), tool_executor=None, **kwargs):
        self.requests.append((message, tools, tool_executor))
        answer = self.answers.pop(0)
        if callable(answer):
            return await answer()
        return answer


class AssignmentTests(unittest.IsolatedAsyncioTestCase):
    request = "job assign Write a comparison of designs A and B."

    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobs.db"
        await self.boot()
        self.original = self.store.create_job("Power", "Handle a power alert")

    async def boot(self, name="mira"):
        self.store = SQLiteJobStore(self.path)
        self.backend = Planner()
        self.app = RobotApplication(
            RobotProfile(name, name.title()), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, jobs_auto_continue=True),
            platform_provider=Platform(), cognition_backend=self.backend, job_store=self.store)
        self.addAsyncCleanup(self.app.stop)
        await self.app.start()
        self.console = RuntimeConsole(self.app)

    async def command(self, request=None):
        return (await self.console.execute_async(request or self.request))[0]

    async def test_create_report_and_retire(self):
        reply = await self.command()
        self.assertIn("JOB2 RUN1 completed", reply)
        self.assertIn("console=REQ", self.console.execute("job show JOB2")[0])
        self.assertIn("smaller design", self.console.execute("job result RUN1")[0])
        self.assertEqual(self.store.get_job(1), self.original)
        self.assertFalse(self.store.get_job(2).enabled)
        with self.assertRaises(ValueError):
            self.store.set_job_enabled(2, True)
        with self.assertRaises(ValueError):
            self.store.update_job_definition(2, description="do more")
        with self.assertRaises(RuntimeError):
            self.app.start_job_run(2)
        self.assertIsNone(self.app.current_job_run)
        self.assertIsNone(self.app.active_goal)
        self.assertEqual(len(self.backend.requests), 2)
        for _, tools, executor in self.backend.requests:
            self.assertEqual(tools, ())
            self.assertIsNone(executor)

    async def test_duplicate_survives_restart(self):
        await self.command()
        await self.app.stop()
        await self.boot()
        self.assertIn("RUN1 completed", await self.command(self.request.replace("Write ", "Write  ")))
        self.assertEqual(self.backend.requests, [])
        self.assertEqual(len(self.store.list_jobs()), 2)

    async def test_immediate_reuse_decline(self):
        self.backend.answers = ['{"answer":"Four"}', '{"reuse":1}', '{"decline":"No timers"}']
        self.assertIn("Four", await self.command("job assign What is two plus two?"))
        self.assertIn("Existing responsibility JOB1", await self.command("job assign Review power alerts"))
        self.assertIn("No timers", await self.command("job assign Start a daily timer"))
        self.assertEqual(self.store.list_jobs(), (self.original,))
        self.assertIsNone(self.app.current_job_run)

    async def test_no_escalation_or_unknown_reference(self):
        for result in ('{"create":"Name","schedule":"daily"}', '{"reuse":2}', '{"reuse":true}',
                       '{"create":"A","create":"B"}', '{"update":1}', '{"spawn":"child"}'):
            self.backend.answers = [result]
            self.assertIn("invalid", await self.command())
        self.assertEqual(self.store.list_jobs(), (self.original,))

    async def test_report_cannot_spawn_or_continue(self):
        self.backend.answers[1] = '{"create":"child"}'
        self.assertIn("RUN1 failed", await self.command())
        self.assertEqual(len(self.store.list_jobs()), 2)
        self.assertIsNone(self.app.current_job_run)
        self.assertEqual(len(self.backend.requests), 2)

    async def test_operator_review_stale_budget_and_cancellation(self):
        call = CognitionToolCall("set_goal", '{"description":"Practice writing"}')

        async def review():
            return await self.app._review_operator_goal(call, "Retain this objective", self.backend)

        async def change():
            self.store.set_job_enabled(1, False)
            return '{"standalone":"yes"}'

        async def cancel():
            raise asyncio.CancelledError

        self.backend.answers = [change, '{"standalone":"yes"}', cancel]
        self.assertIn("rejected", (await review()).output)
        with patch.object(self.app, "_routine_block", side_effect=["blocked", None, "blocked"]):
            self.assertIn("rejected", (await review()).output)
            self.assertIn("rejected", (await review()).output)
        self.assertEqual(len(self.backend.requests), 2)
        with self.assertRaises(asyncio.CancelledError):
            await review()
        self.assertIsNone(self.app.active_goal)
        self.assertIsNone(self.app.current_job_run)

    async def test_review_cannot_replace_concurrent_goal(self):
        async def change():
            self.app.set_goal("Original")
            return '{"standalone":"yes"}'

        self.backend.answers = [change]
        call = CognitionToolCall("set_goal", '{"description":"Other"}')
        result = await self.app._review_operator_goal(call, "Set a goal", self.backend)
        self.assertIn("rejected", result.output)
        self.assertEqual(self.app.active_goal.description, "Original")

    async def test_budget_before_and_after_review(self):
        with patch.object(self.app, "_routine_block", side_effect=["blocked", None, "blocked"]):
            self.assertIn("blocked", await self.command())
            self.assertIn("blocked", await self.command())
        self.assertEqual(len(self.backend.requests), 1)
        self.assertEqual(self.store.list_jobs(), (self.original,))

    async def test_catalog_changed_during_review(self):
        async def change():
            self.store.create_job("Another responsibility")
            return '{"create":"Compare"}'
        self.backend.answers = [change]
        self.assertIn("invalid", await self.command())
        self.assertEqual(len(self.store.list_jobs()), 2)

    async def test_stop_and_repeat_while_live(self):
        started = asyncio.Event()

        async def wait():
            started.set()
            await asyncio.Event().wait()

        self.backend.answers[1] = wait
        task = asyncio.create_task(self.command())
        await asyncio.wait_for(started.wait(), 2)
        self.assertIn("RUN1 running", await self.command())
        await self.app.finish_job_run_by_id(1, JobRunStatus.STOPPED)
        self.assertTrue(task.cancelled())
        self.assertIn("RUN1 stopped", await self.command())
        self.assertEqual(len(self.backend.requests), 2)

    async def test_rollback_on_reservation_failure(self):
        with patch.object(self.store, "create_run", side_effect=RuntimeError):
            self.assertIn("unavailable", await self.command())
        self.assertEqual(self.store.list_jobs(), (self.original,))

    async def test_cog_keeps_existing_job_intact(self):
        await self.app.stop()
        await self.boot("cog")
        existing = self.app.start_job_run(1)
        self.assertIn("RUN2 completed", await self.command())
        self.assertEqual(self.store.get_run(1), existing.run)
        self.assertEqual(self.store.get_job(1), self.original)
        self.assertIn("agent=cog", self.console.execute("job show JOB2")[0])

    async def test_restart_after_pending_claim_does_not_replay(self):
        with patch.object(self.app, "_start_job_occurrence", side_effect=RuntimeError):
            await self.command()
        self.assertEqual(self.store.get_run(1).status, JobRunStatus.PENDING)
        await self.app.stop()
        await self.boot()
        self.assertIn("RUN1 interrupted", await self.command())
        self.assertEqual(self.backend.requests, [])
        with self.assertRaises(ValueError):
            self.store.create_run(2)

    async def test_ordinary_question_does_not_authorize_creation(self):
        self.backend.answers = ['{"create":"Should be inert text"}']
        await self.command("ask What is the smallest design?")
        self.assertEqual(self.store.list_jobs(), (self.original,))

    async def test_no_spend_for_oversize_or_recursive_requests(self):
        self.assertIn("Usage", await self.command("job assign " + "x" * 1201))
        binding = self.app.start_job_run(1)
        token = self.app._job_execution_context.set(self.app._context_for_run(binding.run.id))
        try:
            self.assertIn("unavailable", await self.command())
        finally:
            self.app._job_execution_context.reset(token)
        self.assertEqual(self.backend.requests, [])
        self.assertEqual(self.store.list_jobs(), (self.original,))

    async def test_report_failure_releases_slot(self):
        async def failure():
            raise RuntimeError("provider failure")
        self.backend.answers[1] = failure
        self.assertIn("RUN1 failed", await self.command())
        self.assertEqual(self.app.job_work_slots_occupied, 0)
        self.assertIsNone(self.app.current_job_run)
