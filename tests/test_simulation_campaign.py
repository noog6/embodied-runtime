"""Campaign grants against a real Jobs store and a scripted local agent."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import importlib.util
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime import simulation
from embodied_runtime.app import ApplicationOptions, REPORT_JOB_OUTCOME_TOOL, RobotApplication
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.config import DailyLimits
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.console_protocol import MAX_FRAME
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from embodied_runtime.tasks import Task
from tests.test_simulation import PLAN
from tests.test_workspace_cognition import Platform, ScriptedBackend


class CampaignTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.now = datetime(2026, 12, 18, 15, tzinfo=UTC)
        self.real_worker = simulation.benchmark
        self.worker = self.enterContext(patch.object(simulation, "benchmark", return_value={
            "simulation_only": True, "improved": False, "winner": "baseline",
            "cpu_s": 1, "wall_s": 2}))

    async def build(self, *, daily="0.25", agent="mira", poll=300, seed=7):
        self.backend = ScriptedBackend([("simulate_gait", dict(PLAN, candidates=4, seed=seed))])
        self.app = RobotApplication(
            RobotProfile(agent, "Robot"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, jobs_auto_continue=True,
                               jobs_scheduler_poll_seconds=poll,
                               simulation_daily=DailyLimits(usd=Decimal(daily) if daily else None)),
            platform_provider=Platform(), cognition_backend=self.backend,
            job_store=SQLiteJobStore(self.root / "jobs.db"),
            job_workspace_store=FilesystemJobWorkspaceStore(self.root / "work"),
            wall_clock=lambda: self.now, timezone_name="America/Toronto")
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)
        self.c = self.app.campaign
        self.console = RuntimeConsole(self.app)

    def command(self, args):
        return json.loads(self.console.execute("job simulation campaign " + args)[0])

    def grant(self, days=7):
        self.command(f"create {days} 10:00")
        return self.command("start")

    def hourly(self, days=2, start="10:15", flags="--hourly"):
        draft = self.command(f"create {days} {start} {flags}")
        self.assertEqual(draft["cadence"], "hourly")
        return self.command("start")

    async def test_cog_hourly_ignores_passive_goal_and_unrelated_parked_run(self):
        await self.build(agent="cog")
        self.hourly(start="10:00")
        app = self.app
        binding = app.start_job_run(app.jobs.create_job("Unrelated").id)
        await self.c.offer()
        self.assertEqual(self.c.load()["slots"], {})
        self.assertIn(f"RUN{binding.run.id}", self.c.deferred)
        app._park_current_job_run()
        parked = app._context_for_run(binding.run.id)
        progress = parked.progress
        goal = app.set_goal("Track an order")
        await self.c.offer()
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertIs(app.active_goal, goal)
        self.assertIs(parked.progress, progress)
        self.assertEqual(parked.execution_state, "parked")
        self.assertEqual(self.c.load()["slots"]["2026-12-18T10"]["status"], "closed")

    async def test_parked_motor_job_and_operator_still_protect_campaign_claim(self):
        await self.build(agent="cog")
        record = self.hourly(start="10:00")
        app = self.app
        run = app.start_job_run(record["job"])
        app._park_current_job_run()
        goal = app.set_goal("Hold an unrelated intention")
        await self.c.offer()
        self.assertIn("active_occurrence", self.c.deferred)
        self.assertEqual(self.c.load()["slots"], {})
        await app.finish_job_run_by_id(run.run.id, JobRunStatus.STOPPED)
        operator = await app.episode_coordinator.start_operator("console", "private")
        await self.c.offer()
        self.assertIn(f"blocker_id=E{operator.id}", self.c.deferred)
        self.assertEqual(self.c.load()["slots"], {})
        self.worker.assert_not_called()
        app.episode_coordinator.close(operator, "handled")
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertIs(app.active_goal, goal)

    async def test_daily_campaign_waits_for_goal_less_task_and_preserves_slot(self):
        await self.build()
        self.grant()
        task = self.app.start_task(Task("sensitive description"))
        await self.c.offer()
        self.assertEqual(self.c.load()["slots"], {})
        self.assertIn(str(task.id), self.c.deferred)
        self.assertNotIn("sensitive", self.c.deferred)
        self.app.stop_task()
        goal = self.app.set_goal("Unrelated")
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertIs(self.app.active_goal, goal)

    async def test_hourly_restart_rollback_skips_and_midnight(self):
        await self.build(agent="cog")
        self.hourly()
        await self.c.offer()
        self.worker.assert_not_called()
        self.now += timedelta(minutes=15)
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertEqual(self.c.describe()["current_slot"], "2026-12-18T10")
        await self.app.stop()
        await self.build(agent="cog", seed=8)
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.now += timedelta(hours=4)
        await self.c.offer()
        self.assertIn("incomplete", self.c.deferred)  # scripted provider has no meter
        with self.app.jobs.simulation_day("2026-12-18", write=True) as usage:
            usage.update(unmetered_episodes=0, estimated_usd="0.01")
        await self.c.offer()
        await self.c.offer()
        self.now -= timedelta(hours=2)
        await self.c.offer()
        self.assertEqual(self.worker.await_count, 2)
        self.now = datetime(2026, 12, 19, 5, 15, tzinfo=UTC)
        self.backend.calls = [("simulate_gait", dict(PLAN, candidates=4, seed=9))]
        await self.c.offer()
        self.assertEqual(self.worker.await_count, 3)
        report = self.command("report")
        self.assertEqual(list(report["slots"]), ["2026-12-18T10", "2026-12-18T14", "2026-12-19T00"])
        self.assertEqual(report["experiments_completed"], 3)
        self.assertEqual(report["shared_daily_usage"]["2026-12-18"]["estimated_usd"], "0.01")
        self.assertEqual(report["state"], "active")
        self.now += timedelta(days=1)
        await self.c.offer()
        self.assertEqual(self.command("report")["missed_days"], 0)

    async def test_hourly_budget_blocks_persist_and_reset_daily(self):
        await self.build()
        self.hourly(start="00:00")
        day = "2026-12-18"
        for field, value, reason in (("cpu_ms", 599500, "cpu"), ("wall_ms", 600000, "wall"),
                                     ("estimated_usd", "0.26", "cognition")):
            with self.app.jobs.simulation_day(day, write=True) as usage:
                usage.clear()
                usage[field] = value
            await self.c.offer()
            first = self.command("status")["first_blocked"][day][reason]
            self.now += timedelta(hours=1)
            await self.c.offer()
            self.assertEqual(self.command("status")["first_blocked"][day][reason], first)
        self.worker.assert_not_called()
        self.assertEqual(self.c.load()["slots"], {})
        await self.app.stop()
        await self.build()
        self.assertEqual(set(self.c.load()["first_blocked"][day]), {"cpu", "wall", "cognition"})
        self.now += timedelta(days=1)
        await self.c.offer()
        self.worker.assert_awaited_once()

    async def test_hourly_clock_folds_gaps_and_crash_claim(self):
        await self.build()
        self.now = datetime(2026, 11, 1, 5, 15, tzinfo=UTC)
        self.hourly(start="00:15")
        record = self.c.load()
        record["slots"]["2026-11-01T01"] = {"status": "claimed"}
        self.c.save(record)
        self.now += timedelta(hours=1)  # second 01:15 in Toronto
        await self.c.offer()
        self.worker.assert_not_called()
        self.now += timedelta(hours=1)
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.command("stop")
        self.now = datetime(2027, 3, 14, 6, 59, tzinfo=UTC)
        self.hourly(start="02:15")
        await self.c.offer()
        self.now += timedelta(minutes=16)
        await self.c.offer()
        self.assertEqual(list(self.c.load()["slots"]), ["2027-03-14T03"])

    async def test_hourly_pause_resume_stop_and_last_slot(self):
        await self.build()
        self.hourly(days=1, start="00:00")
        self.command("pause")
        self.now += timedelta(hours=13)
        await self.c.offer()
        self.worker.assert_not_called()
        self.command("resume")
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertEqual(self.c.load()["state"], "finished")
        self.hourly()
        self.command("stop")
        await self.c.offer()
        self.worker.assert_awaited_once()

    async def test_hourly_authority_expires_before_worker(self):
        await self.build()
        self.hourly(start="10:00")
        respond = self.backend.respond
        async def advance(*args, **kwargs):
            if self.backend.calls:
                self.now += timedelta(hours=1)
            return await respond(*args, **kwargs)
        self.backend.respond = advance
        await self.c.offer()
        self.worker.assert_not_called()
        self.assertFalse(self.app.job_execution_contexts)
        self.assertEqual(self.c.load()["slots"]["2026-12-18T10"]["status"], "closed")

    async def test_hourly_target_and_flags(self):
        await self.build()
        for flags in ("--hourly --hourly", "--adaptive --adaptive", "--other", "--hourly extra"):
            with self.assertRaises(ValueError):
                self.c.command(("create 2 10:00 " + flags).split())
        self.hourly(flags="--hourly --adaptive")
        self.assertTrue(self.c.describe()["adaptive"])
        self.command("stop")
        self.hourly(flags="--adaptive --hourly")
        self.assertTrue(self.c.describe()["adaptive"])
        self.command("stop")
        self.hourly(start="10:00")
        self.worker.return_value.update(improved=True, baseline={"score": 1},
                                        evaluation={"score": 2, "fallen": False})
        await self.c.offer()
        self.now += timedelta(hours=1)
        await self.c.offer()
        self.worker.assert_awaited_once()
        report = self.command("report")
        self.assertEqual(report["trials"][0]["nominal_gain_pct"], 100)
        self.assertEqual(report["state"], "target_met")

    async def test_hourly_full_week_report_fits_console(self):
        await self.build()
        self.hourly(days=7, start="00:00")
        record = self.c.load()
        for hour in range(168):
            key = (self.now + timedelta(hours=hour)).strftime("%Y-%m-%dT%H")
            record["slots"][key] = dict(status="closed", run=hour + 1)
        self.c.save(record)
        run = unittest.mock.Mock(job_id=record["job"], result_report="x" * 600,
                                 outcome_summary="y" * 300)
        run.status.value = "completed"
        attempt = dict(plan={"strategy": "validate"}, outcome=dict(status="completed",
                       improved=True, baseline={"score": 1}, evaluation={"score": 1.6, "fallen": False}))
        with patch.object(self.app.jobs, "get_run", return_value=run), \
                patch.object(self.app.jobs, "simulation_history", return_value=[attempt]):
            report = self.console.execute("job simulation campaign report")[0]
        self.assertEqual(json.loads(report)["experiments_completed"], 168)
        self.assertLess(len(json.dumps({"text": report}).encode()), MAX_FRAME)

    async def test_legacy_campaign_remains_daily(self):
        await self.build()
        self.grant(1)
        record = self.c.load()
        record.pop("cadence")
        self.c.save(record)
        self.assertEqual(self.c.describe()["cadence"], "daily")
        await self.c.offer()
        self.assertEqual(list(self.c.load()["slots"]), ["2026-12-18"])
        self.assertEqual(self.c.load()["state"], "finished")

    async def test_ordinary_motor_run_fails_without_consuming_campaign_slot(self):
        await self.build(agent="cog")
        job_id = self.grant()["job"]
        binding = self.app.start_job_run(job_id)
        result = await self.app.work_job_run_once(binding.run.id)
        self.assertEqual(result.disposition.value, "failed")
        saved = self.app.jobs.get_run(binding.run.id)
        self.assertEqual(saved.status.value, "failed")
        self.assertIn("simulate_gait", saved.error_summary)
        self.assertIn("No measurements", saved.result_report)
        self.assertIn("job simulation start", saved.result_report)
        self.assertFalse(self.backend.requests)
        self.worker.assert_not_called()
        self.assertFalse(self.app.job_execution_contexts)
        self.assertFalse(self.command("status")["slots"])

        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertEqual(self.command("report")["experiments_completed"], 1)

    async def test_scheduled_motor_run_closes_without_auto_continuation(self):
        await self.build(agent="cog")
        job_id = self.grant()["job"]
        self.app.jobs.set_schedule(job_id, "10:00", "UTC")
        await self.app._offer_scheduled_job()
        context, = self.app.job_execution_contexts
        await context.active_work_task
        run, = self.app.jobs.list_runs(job_id)
        self.assertEqual(run.status.value, "failed")
        self.assertIsNone(context.continuation)
        self.assertFalse(self.app.job_execution_contexts)
        self.assertFalse(self.backend.requests)
        self.worker.assert_not_called()

    async def test_motor_job_title_alone_does_not_impose_simulation(self):
        await self.build()
        job = self.app.jobs.create_job(simulation.JOB_NAME, "Review prior experiments only.")
        binding = self.app.start_job_run(job.id)
        self.backend.calls.clear()
        await self.app.work_job_run_once(binding.run.id)
        self.assertTrue(self.backend.requests)
        self.worker.assert_not_called()

    async def test_draft_approval_restarts_skipped_dates_and_expiry(self):
        await self.build()
        self.now -= timedelta(minutes=1)
        self.command("create 7 10:00")
        await self.c.offer()
        self.command("start")
        await self.c.offer()
        self.worker.assert_not_called()
        self.now += timedelta(minutes=1)
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.assertIn("motor_campaign", self.backend.requests[0][0])
        self.assertEqual(self.command("report")["experiments_completed"], 1)
        self.assertFalse(self.app.job_execution_contexts)
        await self.app.stop()
        await self.build(seed=8)
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.now += timedelta(days=3)
        await self.c.offer()
        self.assertEqual(self.worker.await_count, 2)
        self.assertIn("RUN1.json", self.backend.requests[0][0])
        self.now += timedelta(days=4)
        await self.c.offer()
        report = self.command("report")
        self.assertEqual((report["state"], report["missed_days"]), ("expired", 5))
        self.assertEqual(len(self.app.jobs.list_runs(1)), 2)

    async def test_poll_pause_cancels_only_active_occurrence(self):
        entered = asyncio.Event()
        async def wait(**kwargs):
            entered.set()
            await asyncio.Event().wait()
        self.worker.side_effect = wait
        await self.build(poll=0.02)
        self.grant()
        await asyncio.wait_for(entered.wait(), 2)
        self.command("pause")
        await asyncio.gather(self.c.worker, return_exceptions=True)
        self.assertFalse(self.app.job_execution_contexts)
        self.assertEqual(self.command("report")["trials"][0]["outcome"]["status"], "cancelled")
        self.command("resume")
        await self.c.offer()
        self.worker.assert_awaited_once()
        self.command("stop")
        self.now += timedelta(days=1)
        await self.c.offer()
        self.assertEqual(self.command("status")["state"], "stopped")
        self.worker.assert_awaited_once()

    async def test_conflicts_pause_and_budget_are_not_grants(self):
        await self.build()
        self.grant()
        stale = self.c.load()
        self.command("pause")
        with self.assertRaises(RuntimeError):
            self.c.save(stale)
        await self.c.offer()
        self.command("resume")
        with self.app.jobs.simulation_day("2026-12-18", write=True) as usage:
            usage["estimated_usd"] = "0.25"
        await self.c.offer()
        self.assertIn("threshold", self.command("status")["deferred"])
        self.now += timedelta(days=1)
        self.app.jobs.set_schedule(1, "10:00", "UTC")
        await self.c.offer()
        self.assertIn("conflicting", self.command("status")["deferred"])
        self.assertFalse(self.app.jobs.list_runs(1))
        self.worker.assert_not_called()

    async def test_scope_and_changed_limits(self):
        await self.build()
        self.grant()
        await self.app.stop()
        await self.build(agent="other")
        await self.c.offer()
        self.assertIsNone(self.c.load())
        await self.app.stop()
        await self.build(daily="0.50")
        await self.c.offer()
        self.assertIn("changed", self.command("status")["deferred"])
        self.worker.assert_not_called()

    async def test_success_halts_and_report_is_grounded(self):
        self.worker.return_value.update(improved=True, winner="candidate",
            baseline={"score": .07}, evaluation={"score": .11, "fallen": False})
        await self.build()
        self.grant()
        await self.c.offer()
        self.assertEqual(self.command("report")["target_runs"], [1])
        self.assertEqual(self.command("status")["state"], "target_met")
        self.now += timedelta(days=1)
        await self.c.offer()
        self.worker.assert_awaited_once()

    async def test_no_effect_is_not_an_experiment(self):
        await self.build()
        self.backend.calls.clear()
        self.grant(1)
        await self.c.offer()
        report = self.command("report")
        self.assertEqual(report["experiments_completed"], 0)
        self.assertEqual(report["state"], "finished")

    async def test_invalid_and_unbudgeted_campaigns(self):
        await self.build(daily=None)
        for cmd in ("create 8 09:00", "create 7 25:00", "create 1 09:00", "start", "resume"):
            with self.assertRaises(ValueError):
                self.c.command(cmd.split())
        self.assertIsNone(self.c.load())

    @unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("mujoco"),
                         "optional Linux simulation extra")
    async def test_real_worker_from_scheduler_without_manual_job_work(self):
        self.worker.side_effect = self.real_worker
        await self.build(poll=0.05)
        self.backend.calls.append((REPORT_JOB_OUTCOME_TOOL.name, {
            "disposition": "completed", "summary": "Simulation only",
            "report": "Checked saved gait", "readiness": None, "delay_seconds": None}))
        self.grant(1)
        async with asyncio.timeout(100):
            while self.command("status")["state"] == "active":
                await asyncio.sleep(.05)
        report = self.command("report")
        self.assertEqual(report["experiments_completed"], 1, report)
        self.assertEqual(report["trials"][0]["assessment_excerpt"], "Checked saved gait")
        self.assertEqual(self.backend.results[0]["rollouts"], 15)
        self.assertGreater(report["measured_cpu_s"], 0)
        self.assertEqual(self.app.simulation_budget()["usage"]["open_workers"], 0)


    async def test_interrupted_claim_and_clock_rollback_do_not_grant_again(self):
        await self.build()
        record = self.grant()
        record.pop("deferred")
        record["slots"]["2026-12-19"] = {"status": "claimed"}
        self.c.save(record)
        await self.app.stop()
        await self.build()
        await self.c.offer()
        self.now += timedelta(days=1)
        await self.c.offer()
        self.worker.assert_not_called()
        self.assertEqual(self.command("report")["experiments_completed"], 0)
        self.now += timedelta(days=1)
        await self.c.offer()
        self.worker.assert_awaited_once()

    async def test_revoke_between_planning_and_worker(self):
        await self.build()
        self.grant()
        respond = self.backend.respond
        async def revoke(*args, **kwargs):
            if self.backend.calls:
                self.command("stop")
            return await respond(*args, **kwargs)
        self.backend.respond = revoke
        await self.c.offer()
        self.worker.assert_not_called()
        self.assertEqual(self.command("status")["state"], "stopped")
        self.assertFalse(self.app.job_execution_contexts)

    def directional_history(self):
        store = self.app.jobs
        job = self.app.simulation_job()
        params = dict(amplitude_rad=.28, frequency_hz=1.62, phase_rad=3.07, bias_rad=-.05)
        self.child = dict(controller="candidate_1", parameters=params,
                          trials=[dict(friction=f, fallen=False) for f in (.8, 1.1)])
        self.win = dict(status="completed", winner="parent", improved=True,
                        baseline={"score": .07}, check_friction=[.7, .95, 1.2],
                        check_scores=dict(parent=[.3, .2, .4], baseline=[.18, .07, .02], idle=[0]*3),
                        beats_references_everywhere=True,
                        evaluation=dict(friction=.95, forward_m=.45, lateral_m=.25,
                                        score=.2, fallen=False))
        for strategy, source, count, outcome in (
                ("refine", "baseline", 1, dict(status="completed", controllers=[self.child])),
                ("validate", "RUN1/candidate_1", 0, self.win)):
            run = store.create_run(job.id)
            store.transition_run(run.id, JobRunStatus.RUNNING)
            plan = simulation.adaptive_plan(store, job.id, run.id, **PLAN, strategy=strategy,
                                            source=source, challenger="-", candidates=count, seed=0)
            store.plan_simulation(job.id, run.id, 1, plan)
            store.finish_simulation(job.id, run.id, 1, outcome)
            store.transition_run(run.id, JobRunStatus.COMPLETED, outcome_summary="done")

    async def test_directional_draft_requires_validated_parent(self):
        await self.build()
        self.directional_history()
        for flags in ("--directional RUN2", "--adaptive --directional RUN1",
                      "--adaptive --directional RUN3", "--adaptive --directional baseline"):
            with self.assertRaises(ValueError):
                self.c.command(("create 3 00:00 " + flags).split())
            self.assertIsNone(self.c.load())
        draft = self.command("create 3 00:00 --adaptive --hourly --directional RUN2")
        self.assertEqual(draft["directional"]["minimum_forward_m"], .36)
        self.assertEqual(draft["directional"]["source"], "RUN1/candidate_1")
        self.assertEqual(draft["state"], "draft")
        self.assertEqual(draft["limits"]["usd"], "0.250000")
        draft["directional"]["minimum_forward_m"] = .01
        self.c.save(draft)
        with self.assertRaisesRegex(ValueError, "reference changed"):
            self.c.command(["start"])
        self.worker.assert_not_awaited()

    async def test_directional_rejects_unrelated_search(self):
        await self.build()
        self.directional_history()
        self.command("create 3 00:00 --adaptive --hourly --directional RUN2")
        self.command("start")
        self.backend.calls = [("simulate_gait", dict(PLAN, strategy="refine", source="baseline",
                                                     challenger="-", candidates=1, seed=4))]
        await self.c.offer()
        self.worker.assert_not_awaited()
        self.assertEqual(self.command("report")["experiments_completed"], 0)

    async def test_directional_refine_then_validate_after_restart(self):
        await self.build()
        self.directional_history()
        self.command("create 3 00:00 --adaptive --hourly --directional RUN2")
        self.command("start")
        for strategy, source, count in (("refine", "RUN1/candidate_1", 1),
                                        ("validate", "RUN3/candidate_1", 0)):
            self.backend.calls = [("simulate_gait", dict(PLAN, strategy=strategy, source=source,
                                  challenger="-", candidates=count, seed=count))]
            self.worker.return_value.update(self.win, evaluation=dict(self.win["evaluation"],
                                             forward_m=.36, lateral_m=-.035, score=.325))
            self.worker.return_value.pop("status")
            if count:
                self.child["parameters"]["amplitude_rad"] += .001
                self.worker.return_value.update(controllers=[self.child], winner="candidate_1")
            await self.c.offer()
            report = self.command("report")
            self.assertTrue(report["trials"][-1]["nominal_target_met"], report)
            if count:
                self.assertEqual(report["state"], "active")
                await self.app.stop()
                self.now += timedelta(days=1)
                await self.build()
        self.assertEqual(report["target_runs"], [4], (report, self.backend.results))
        self.assertEqual(report["state"], "target_met")
        self.assertEqual(report["experiments_completed"], 2)

    async def test_directional_thresholds_and_all_three_checks(self):
        await self.build()
        self.directional_history()
        target = self.command("create 3 00:00 --adaptive --directional RUN2")["directional"]
        for forward, drift, fallen, expected in (
                (.45, .25, False, False), (.35999, 0, False, False),
                (.36, -.036, False, False), (.36, .036, False, False),
                (.36, .03599, False, True), (.36, 0, True, False)):
            evaluation = dict(friction=.95, forward_m=forward, lateral_m=drift, fallen=fallen)
            self.assertEqual(simulation.directional.nominal_pass(target, evaluation), expected)
        for score in (None, .18, .17):
            self.win["check_scores"]["parent"][0] = score
            self.assertFalse(simulation.directional.validated({"strategy": "validate"}, self.win))

    async def test_adaptive_requires_confirmation(self):
        await self.build()
        self.worker.return_value.update(improved=True, baseline={"score": 1},
                                        evaluation={"score": 2, "fallen": False})
        self.backend.calls = [("simulate_gait", dict(PLAN, strategy="refine", source="baseline",
                                                     challenger="-", candidates=2, seed=8))]
        self.command("create 7 10:00 --adaptive")
        self.command("start")
        await self.c.offer()
        report = self.command("report")
        self.assertTrue(report["trials"][0]["nominal_target_met"])
        self.assertFalse(report["trials"][0]["target_met"])
        self.assertEqual(report["state"], "active")

    @unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("mujoco"),
                         "optional Linux simulation extra")
    async def test_adaptive_search_then_validate_after_restart(self):
        self.worker.side_effect = self.real_worker
        await self.build()
        self.command("create 7 10:00 --adaptive")
        self.command("start")
        for strategy, source, count, seed in (
                ("refine", "baseline", 4, 8), ("validate", "RUN1/candidate_3", 0, 0)):
            self.backend.calls = [
                ("simulate_gait", dict(PLAN, strategy=strategy, source=source, challenger="-",
                                       candidates=count, seed=seed)),
                (REPORT_JOB_OUTCOME_TOOL.name, dict(disposition="completed", summary="Simulation only",
                 report="Checked gait", readiness=None, delay_seconds=None))]
            await self.c.offer()
            report = self.command("report")
            self.assertEqual(report["trials"][-1]["outcome"]["status"], "completed", report)
            if strategy == "refine":
                self.assertTrue(report["trials"][0]["outcome"]["child_beats_parent"])
                await self.app.stop()
                self.now += timedelta(days=1)
                await self.build()
        evidence = simulation.candidate_evidence(self.app.jobs, 2)
        self.assertEqual(evidence["sources"], ["RUN1/candidate_3"])
        self.assertTrue(evidence["improved"])
        self.assertFalse(evidence["beats_references_everywhere"])
        self.assertEqual(self.backend.results[0]["rollouts"], 9)
        research = json.loads(self.console.execute("job simulation research JOB1")[0])
        self.assertEqual(research["best_nominal_gain"]["source"], "RUN1/candidate_3")
        self.assertEqual(research["best_nominal_gain"]["check"]["failed_or_unproven_at"], [.7])
        self.assertIsNone(research["best_across_checks"])
        self.assertEqual(self.app.simulation_budget()["usage"]["open_workers"], 0)

    async def test_research_crosses_campaign_boundary_without_granting_a_slot(self):
        await self.build()
        self.grant(1)
        await self.c.offer()
        await self.app.stop()
        self.now += timedelta(days=1)
        await self.build(seed=8)
        self.command("create 2 10:00 --adaptive")
        before = self.command("status")
        result = json.loads(self.console.execute("job simulation research JOB1")[0])
        self.assertEqual(result["last_search"]["seed"], 7)
        self.assertEqual(self.command("status"), before)
        self.assertFalse(self.backend.requests)
        self.assertEqual(self.worker.await_count, 1)
        self.command("start")
        await self.c.offer()
        self.assertIn("motor_research_continuity", self.backend.requests[0][0])
        self.assertIn("last_search", self.backend.requests[0][0])
        self.assertEqual(len(self.command("report")["trials"]), 1)

    async def test_operator_sees_adaptive_checks_even_when_budget_blocked(self):
        await self.build()
        self.command("create 7 10:00 --adaptive")
        original = self.command("start")
        with self.app.jobs.simulation_day("2026-12-18", write=True) as usage:
            usage["estimated_usd"] = "0.3658320"
        self.backend.calls = [("inspect_capability_catalog", {"name": "simulate_gait"})]
        await self.app.request_cognition("Can a campaign validate a retained candidate?")
        detail = self.backend.results[0]
        self.assertFalse(detail["offered_here"])
        contract = detail["contract"]
        self.assertEqual(contract["offered_strategies"], [])
        self.assertTrue(contract["campaign"]["adaptive"])
        self.assertEqual(contract["campaign"]["state"], "active")
        self.assertEqual(contract["campaign"]["earliest"], "10:00")
        self.assertIn("threshold", contract["daily_budget"]["new_episode_blocked"])
        self.assertEqual(contract["adaptive"]["checks"], list(simulation.adaptive.CHECKS))
        self.assertIn("compare", self.backend.requests[-1][0])
        args = dict(PLAN, strategy="validate", candidates=0, seed=0,
                    source="RUN1527/candidate_1", challenger="-")
        result = await self.app._execute_cognition_tool(CognitionToolCall("simulate_gait", json.dumps(args)))
        self.assertEqual(json.loads(result.output)["status"], "rejected")
        self.assertEqual(self.command("status"), original)
        self.assertFalse(self.app.jobs.list_runs(1))
        self.worker.assert_not_called()

    async def test_lookup_inside_adaptive_run_preserves_grant(self):
        await self.build()
        self.command("create 1 10:00 --adaptive")
        self.command("start")
        self.backend.calls = [
            ("inspect_capability_catalog", {"name": "simulate_gait"}),
            ("simulate_gait", dict(PLAN, strategy="refine", source="baseline",
                                   challenger="-", candidates=1, seed=7))]
        await self.c.offer()
        detail = self.backend.results[0]
        self.assertTrue(detail["offered_here"])
        self.assertIn("strategy", detail["required"])
        contract = detail["contract"]
        self.assertEqual(contract["offered_protocol"], "adaptive")
        self.assertEqual(contract["offered_strategies"], contract["supported_strategies"])
        self.assertEqual(contract["campaign"]["today_slot"], "claimed")
        self.worker.assert_awaited_once()

    async def test_campaign_inspection_never_persists_expiry(self):
        await self.build()
        self.grant(1)
        original = self.app.jobs.get_campaign("mira")
        self.now += timedelta(days=1)
        snapshot = self.c.describe()
        self.assertEqual(snapshot["state"], "expired")
        self.assertFalse(snapshot["adaptive"])
        self.assertEqual(self.app.jobs.get_campaign("mira"), original)
