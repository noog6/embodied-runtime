"""Evidence boundaries and experiment identity for local gait research."""

import math
import unittest
from unittest.mock import Mock

from embodied_runtime import simulation as sim
from tests.test_simulation import PLAN


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.row = dict(controller="candidate_1",
                        parameters=dict(zip(sim.gait.RANGES, sim.gait.BASELINE)),
                        trials=[dict(friction=mu, fallen=False) for mu in sim.gait.TRAINING])
        self.row["parameters"]["frequency_hz"] = 1.1
        self.other = dict(self.row, controller="candidate_2",
                          parameters=dict(self.row["parameters"], frequency_hz=1.2))
        self.plan = sim.experiment_plan(**PLAN, candidates=2, seed=7)
        self.store.simulation_history.return_value = [dict(
            plan=self.plan, attempt=1, outcome=dict(status="completed", controllers=[self.row, self.other]))]

    def resolve(self, source="RUN1/candidate_1", **kwargs):
        args = dict(PLAN, candidates=0, seed=0, strategy="validate", source=source, challenger="-")
        return sim.adaptive_plan(self.store, 5, 3, **dict(args, **kwargs))

    def test_same_job_earlier_runs_and_duplicate_identity(self):
        a, b = "RUN1/candidate_1", "RUN1/candidate_2"
        self.assertEqual(self.resolve(a)["parent_parameters"], [self.row["parameters"]])
        self.store.simulation_history.assert_called_once_with(5, run_id=1, include_controllers=True)
        self.assertEqual(self.resolve(a, strategy="compare", challenger=b)["experiment_key"],
                         self.resolve(b, strategy="compare", challenger=a)["experiment_key"])
        self.assertEqual(self.resolve(a)["experiment_key"], self.resolve("RUN2/candidate_1")["experiment_key"])
        self.assertNotIn("parent_parameters", self.resolve("-", strategy="explore"))
        for invalid in ("RUN3/candidate_1", "RUN1/idle", "RUN1/candidate_3", "baseline", "../x"):
            with self.assertRaises(ValueError):
                self.resolve(invalid)
        for kwargs in (dict(strategy="compare", challenger=a), dict(seed=8),
                       dict(strategy="refine", candidates=5), dict(strategy="explore")):
            with self.assertRaises(ValueError):
                self.resolve(**kwargs)

    def test_incompatible_or_invalid_evidence(self):
        self.row["trials"][0]["fallen"] = True
        with self.assertRaises(ValueError):
            self.resolve()
        self.row["trials"][0]["fallen"] = False
        for invalid in (math.nan, 42, True):
            self.row["parameters"]["frequency_hz"] = invalid
            with self.assertRaises(ValueError):
                self.resolve()
        self.row["parameters"]["frequency_hz"] = 1.1
        self.plan["experiment_key"] = "obsolete"
        with self.assertRaises(ValueError):
            self.resolve()

    def test_bounded_repeatable_neighbours(self):
        parent = [hi for lo, hi in sim.gait.RANGES.values()]
        samples = list(sim.adaptive.neighbours(parent, 4, 11))
        self.assertEqual(samples, list(sim.adaptive.neighbours(parent, 4, 11)))
        for sample in samples:
            for x, (name, (lo, hi)) in zip(sample, sim.gait.RANGES.items()):
                self.assertTrue(lo <= x <= hi)
                delta = math.remainder(x - hi, math.tau) if name == "phase_rad" else x - hi
                self.assertLessEqual(abs(delta), .05 * (hi - lo))
