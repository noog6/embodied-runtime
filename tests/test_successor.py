"""Delegation against the real scheduler, SQLite Job store and scripted cognition."""

import asyncio
from datetime import timedelta
from decimal import Decimal
import unittest

from embodied_runtime import simulation
from embodied_runtime.jobs import JobRunStatus
from embodied_runtime.observability import EPISODE_COSTS
from tests import test_simulation_campaign as campaigns
from tests.test_objective_replay import archive
from tests.test_simulation import PLAN


def candidate(parameters):
    return dict(controller="candidate_1", parameters=parameters,
                trials=[dict(friction=f, fallen=False) for f in simulation.gait.TRAINING])


class DelegationTests(unittest.IsolatedAsyncioTestCase):
    setUp = campaigns.CampaignTests.setUp
    build = campaigns.CampaignTests.build
    command = campaigns.CampaignTests.command

    async def seed(self):
        await self.build(agent="cog")
        self.command("create 1 10:00 --adaptive --hourly")
        self.command("start")
        jobs = self.app.jobs
        fixture = archive(run=2)
        parent = fixture["validation_attempt"]
        parent["plan"]["sources"] = ["RUN1/candidate_1"]
        for plan, outcome in (
            (simulation.experiment_plan(**dict(PLAN, candidates=1, seed=8)),
             dict(status="completed", controllers=[candidate(fixture["parameters"])])),
            (parent["plan"], parent["outcome"]),
        ):
            run = jobs.create_run(1)
            jobs.transition_run(run.id, JobRunStatus.RUNNING)
            jobs.plan_simulation(1, run.id, 1, plan)
            jobs.finish_simulation(1, run.id, 1, outcome)
            jobs.transition_run(run.id, JobRunStatus.COMPLETED, outcome_summary="verified")
        record = self.c.load()
        record.update(state="target_met", slots={"2026-12-18T10": dict(status="closed", run=2)})
        self.c.save(record)
        self.source = "RUN1/candidate_1"
        self.child = "RUN3/candidate_1"
        self.params = dict(fixture["parameters"], amplitude_rad=0.21)
        self.worker.return_value.update(controllers=[candidate(self.params)])
        self.script("refine", self.source)
        self.preview = self.command("preview JOB1 RUN2")
        self.delegate = "delegate JOB1 RUN2 " + self.preview["preview_id"]

    def script(self, strategy, source, *, metered=True):
        if metered:
            original = self.backend.respond

            async def priced(*args, **kwargs):
                EPISODE_COSTS.get().append(("estimated", Decimal("0.001")))
                return await original(*args, **kwargs)
            self.backend.respond = priced
        self.backend.calls = [
            ("simulate_gait", dict(PLAN, strategy=strategy, source=source, challenger="-",
                                   candidates=1 if strategy == "refine" else 0,
                                   seed=99 if strategy == "refine" else 0)),
            ("report_job_outcome", dict(disposition="completed", summary="Checked", report="Simulation",
                                       readiness=None, delay_seconds=None))]

    def grant(self):
        self.assertEqual(self.command(self.delegate)["state"], "offered")

    def status(self):
        return self.command("status")["successor"]

    async def test_refine_restart_then_validate_once(self):
        await self.seed()
        await self.c.offer()
        self.assertFalse(self.preview["authorized"])
        self.assertFalse(self.backend.requests)
        self.grant()
        self.assertEqual(self.c.describe()["successor"]["state"], "offered")
        await asyncio.gather(self.c.offer(), self.c.offer())
        self.assertEqual(self.status()["state"], "waiting", self.backend.results)
        await self.c.offer()
        self.worker.assert_awaited_once()
        await self.app.stop()
        self.now += timedelta(hours=1)
        await self.build(agent="cog")
        self.script("validate", self.child)
        outcome = archive(4, 0.4, -0.03)["validation_attempt"]["outcome"]
        outcome.pop("status")
        self.worker.return_value = dict(outcome, cpu_s=1, wall_s=1)
        await self.c.offer()
        self.assertEqual(self.status()["state"], "finished", self.backend.results)
        self.assertEqual(self.status()["verdict"], "pass")
        self.assertEqual(self.status()["runs"], [3, 4])
        self.assertEqual(self.command("report")["target_runs"], [2])
        await self.c.offer()
        self.assertEqual(self.worker.await_count, 2)
        with self.assertRaises(ValueError):
            self.c.command(self.delegate.split())

    async def test_exact_scope_and_revocation(self):
        await self.seed()
        for bad in ("preview JOB2 RUN2", "preview JOB1 RUN1", "delegate JOB1 RUN2 forged"):
            with self.assertRaises(ValueError):
                self.c.command(bad.split())
        self.grant()
        for bad in (self.delegate, "create 1 11:00", "revoke JOB1 RUN1"):
            with self.assertRaises(ValueError):
                self.c.command(bad.split())
        self.assertEqual(self.command("revoke JOB1 RUN2")["state"], "revoked")
        await self.c.offer()
        self.assertFalse(self.backend.requests)
        with self.assertRaises(ValueError):
            self.c.command(self.delegate.split())

    async def test_wrong_source_declines_without_worker(self):
        await self.seed()
        self.grant()
        self.script("refine", "baseline", metered=False)
        await self.c.offer()
        self.worker.assert_not_awaited()
        self.assertEqual(self.status()["state"], "no_experiment")

    async def test_expiry(self):
        await self.seed()
        self.grant()
        self.now += timedelta(hours=6)
        await self.c.offer()
        self.assertEqual(self.status()["state"], "expired")
        self.assertEqual(self.c.describe()["successor"]["state"], "expired")
        self.assertFalse(self.backend.requests)

    async def test_parent_redefinition(self):
        await self.seed()
        self.grant()
        self.app.jobs.set_carry_forward_enabled(1, True)
        await self.c.offer()
        self.assertEqual(self.status()["state"], "blocked")
        self.assertFalse(self.backend.requests)

    async def test_stale_claim_and_budget(self):
        await self.seed()
        self.grant()
        stale = self.c.load()
        with self.app.jobs.simulation_day("2026-12-18", write=True) as usage:
            usage["estimated_usd"] = "0.25"
        await self.c.offer()
        self.assertEqual(self.status()["state"], "blocked")
        with self.assertRaises(RuntimeError):
            self.c.save(stale)
        self.assertFalse(self.backend.requests)

    async def test_busy_then_decline(self):
        await self.seed()
        self.grant()
        self.backend.calls.clear()
        operator = await self.app.episode_coordinator.start_operator("console", "private")
        await self.c.offer()
        self.assertEqual(self.status()["state"], "offered")
        self.app.episode_coordinator.close(operator, "handled")
        await self.c.offer()
        self.assertEqual(self.status()["state"], "no_experiment")
        await self.c.offer()
        self.assertEqual(self.status()["runs"], [3])
        self.worker.assert_not_called()

    async def test_refusal_consumes_single_opportunity(self):
        await self.seed()
        self.grant()
        self.worker.side_effect = simulation.Refusal("low memory", "admission", {})
        self.backend.calls.insert(1, self.backend.calls[0])
        await self.c.offer()
        self.assertFalse(self.backend.results[0]["retryable"])
        self.assertEqual(self.status()["state"], "inconclusive")
        self.assertEqual(self.status()["experiment"], "refused")
        self.worker.assert_awaited_once()

    async def test_invalid_second_source(self):
        await self.seed()
        self.grant()
        await self.c.offer()
        self.script("validate", self.source, metered=False)
        self.now += timedelta(hours=1)
        await self.c.offer()
        self.assertEqual(self.status()["state"], "no_experiment")
        self.worker.assert_awaited_once()

    async def test_revoke_during_backend(self):
        await self.seed()
        self.grant()
        respond = self.backend.respond

        async def revoke(*args, **kwargs):
            self.backend.respond = respond
            self.command("stop")
            return await respond(*args, **kwargs)

        self.backend.respond = revoke
        await self.c.offer()
        self.assertEqual(self.status()["state"], "revoked")
        self.worker.assert_not_called()

    async def test_cancel_in_flight_never_replays(self):
        await self.seed()
        self.grant()
        started = asyncio.Event()

        async def wait(**kwargs):
            started.set()
            await asyncio.Event().wait()

        self.worker.side_effect = wait
        self.c.worker = asyncio.create_task(self.c.offer())
        await asyncio.wait_for(started.wait(), timeout=5)
        self.command("revoke JOB1 RUN2")
        await asyncio.gather(self.c.worker, return_exceptions=True)
        self.assertEqual(self.status()["state"], "revoked")
        await self.c.offer()
        self.worker.assert_awaited_once()

    async def test_cross_midnight_threshold(self):
        await self.seed()
        self.now += timedelta(hours=13, minutes=30)
        self.grant()
        await self.c.offer()
        self.assertEqual(self.status()["state"], "waiting")
        self.now += timedelta(hours=1)
        with self.app.jobs.simulation_day("2026-12-19", write=True) as usage:
            usage["estimated_usd"] = "0.249"
        self.assertIsNone(self.app.simulation_budget()["new_episode_blocked"])
        await self.c.offer()
        self.assertEqual(self.status()["state"], "blocked")
        self.worker.assert_awaited_once()

    async def test_missing_cost_blocks_second_episode(self):
        await self.seed()
        self.grant()
        self.backend.respond = type(self.backend).respond.__get__(self.backend)
        await self.c.offer()
        self.assertEqual(self.status()["state"], "blocked")
        self.assertIn("accounting", self.status()["reason"])
        self.worker.assert_awaited_once()

    async def test_crash_after_claim_does_not_repeat(self):
        await self.seed()
        self.grant()
        record = self.c.load()
        record["successor"]["state"] = "refining"
        self.c.save(record)
        await self.app.stop()
        await self.build(agent="cog")
        await self.c.offer()
        self.assertFalse(self.backend.requests)
        self.assertEqual(self.command("stop")["state"], "revoked")

    async def test_invalid_evidence_and_stale_preview(self):
        await self.seed()
        self.app.jobs.set_carry_forward_enabled(1, True)
        with self.assertRaises(ValueError):
            self.c.command(self.delegate.split())
        self.app.jobs.plan_simulation(1, 2, 2, dict(experiment_key="missing", strategy="refine"))
        with self.assertRaises(ValueError):
            self.c.command("preview JOB1 RUN2".split())
        self.assertFalse(self.backend.requests)

    async def test_no_replay_when_refinement_changed(self):
        await self.seed()
        self.grant()
        await self.c.offer()
        self.now += timedelta(hours=1)
        self.app.jobs.plan_simulation(1, 3, 2, dict(experiment_key="missing", strategy="refine"))
        await self.c.offer()
        self.assertEqual(self.status()["state"], "blocked")
        self.worker.assert_awaited_once()

    async def test_excess_drift_cannot_reuse_parent_score_target(self):
        await self.seed()
        self.grant()
        await self.c.offer()
        self.now += timedelta(hours=1)
        self.script("validate", self.child, metered=False)
        outcome = archive(4)["validation_attempt"]["outcome"]
        outcome.pop("status")
        self.worker.return_value = dict(outcome, cpu_s=1, wall_s=1)
        await self.c.offer()
        self.assertEqual(self.status()["verdict"], "fail")
        self.assertEqual(self.status()["checks"][1]["status"], "fail")
        self.assertEqual(self.command("status")["state"], "target_met")

    async def test_threshold_rechecked_before_worker(self):
        await self.seed()
        self.grant()
        with self.app.jobs.simulation_day("2026-12-18", write=True) as usage:
            usage["estimated_usd"] = "0.249"
        await self.c.offer()
        self.assertTrue(self.backend.requests)
        self.worker.assert_not_awaited()
        self.assertEqual(self.status()["state"], "no_experiment")
