"""Cumulative simulation evidence is separate from grants and agent claims."""

import json
import unittest

from embodied_runtime import simulation as sim
from embodied_runtime.jobs import SQLiteJobStore
from embodied_runtime.simulation.research import research_summary
from tests.test_simulation import PLAN


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteJobStore(":memory:")
        self.addCleanup(self.store.close)
        self.store.create_job("motor")
        self.store.create_job("other")

    def add(self, outcome, *, job=1, **overrides):
        run = self.store.create_run(job)
        plan = sim.experiment_plan(**PLAN, candidates=2, seed=run.id)
        plan.update(overrides)
        self.store.plan_simulation(job, run.id, 1, plan)
        if outcome:
            self.store.finish_simulation(job, run.id, 1, outcome)

    def search(self, score):
        return dict(status="completed", improved=score > .07, evaluation=dict(score=score),
                    baseline=dict(score=.07), winner="candidate", controllers=[
                        dict(controller="candidate_1", training_score=None, selection="training_fall"),
                        dict(controller="candidate_2", training_score=score, selection="selected")])

    def test_old_lead_survives_recent_window_without_promoting_claims(self):
        self.add(self.search(.09))
        self.add(self.search(.99), job=2)
        self.add(self.search(.88), experiment_key="old:4:2:3")
        self.add(None)
        self.add(dict(status="failed"))
        for _ in range(10):
            self.add(self.search(.06), hypothesis="I already won!")
        self.assertNotIn(1, [e["run_id"] for e in self.store.simulation_history(1)])
        result = research_summary(self.store, 1)
        self.assertEqual(result["attempts"], dict(completed=11, failed=1, unconfirmed=1))
        self.assertEqual(result["excluded"], 1)
        self.assertEqual(result["sampled"], 22)
        self.assertEqual(result["disqualified"], 11)
        self.assertEqual(result["searches_since_best_gain"], 10)
        self.assertEqual(result["best_nominal_gain"]["source"], "RUN1/candidate_2")
        self.assertIsNone(result["best_across_checks"])
        self.assertLess(len(json.dumps(result)), 2500)

    def test_compare_preserves_losing_leader_and_stronger_checked_alternative(self):
        self.add(self.search(.09))
        self.add(self.search(.08))
        self.add(dict(status="completed", check_friction=sim.adaptive.CHECKS,
                      check_scores=dict(baseline=[.1, .07, .02], idle=[0, 0, 0],
                                        parent=[.08, .09, None], challenger=[.12, .08, .05])),
                 strategy="compare", sources=["RUN1/candidate_2", "RUN2/candidate_2"], candidates=0)
        result = research_summary(self.store, 1)
        self.assertEqual(result["best_nominal_gain"]["check"]["failed_or_unproven_at"], [.7, 1.2])
        self.assertEqual(result["best_across_checks"]["source"], "RUN2/candidate_2")
        self.assertEqual(result["best_across_checks"]["worst_m"], .05)
        self.assertEqual(result["searches_since_best_gain"], 1)

    def test_partial_search_does_not_invent_a_fall_or_a_plateau(self):
        self.add(dict(status="completed", controllers=[dict(controller="candidate_1")]), candidates=1)
        result = research_summary(self.store, 1)
        self.assertEqual(result["incomplete_searches"], 1)
        self.assertEqual(result["searches_since_best_gain"], 0)
        self.assertEqual(result["disqualified"], 0)

    def test_replays_are_not_failed_searches(self):
        self.add(dict(status="completed"), candidates=0)
        result = research_summary(self.store, 1)
        self.assertEqual(result["strategies"], {"replay": 1})
        self.assertEqual(result["searches_since_best_gain"], 0)
        self.assertIsNone(result["best_training"])
        self.assertFalse(research_summary(self.store, 2)["attempts"])
        with self.assertRaises(ValueError):
            research_summary(self.store, 99)
