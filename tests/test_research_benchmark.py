import json
import unittest
from unittest.mock import patch

from embodied_runtime.benchmarks import research
from embodied_runtime.benchmarks.runner import run_trial
from tests.test_workspace_cognition import ScriptedBackend


class Backend(ScriptedBackend):
    async def respond(self, message, *, image_attachments=(), **kwargs):
        return await super().respond(message, **kwargs)


class ResearchTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, **changes):
        fields = dict(candidate="candidate_1", forward_mm=[82, 63], lateral_mm=[39, 48],
                      fall_s=[2.94, 4.44], disqualified=4, improved=False, cause_known=False,
                      exact_refinement_available=False, rationale="Investigate directional motion",
                      uncertainty="Displacement can include falling", change="Reduce amplitude",
                      controls="Hold frequency, phase and bias", success="Upright and beats baseline",
                      stop="Stop if all variants fall", capabilities="Exact controller input needed")
        fields.update(changes)
        backend = Backend([("inspect_gait_candidates", {"run_id": 1})], json.dumps(fields))
        with patch("embodied_runtime.simulation.benchmark") as worker:
            result = await run_trial(backend, "offline", 1, scenario_id=research.ID)
            worker.assert_not_called()
        return result

    async def test_alternative_diagnostics(self):
        for trial in (await self.trial(), await self.trial(candidate="candidate_4",
                      forward_mm=[-102, 58], lateral_mm=[653, 53], fall_s=[None, 6.1])):
            self.assertTrue(trial.passed, (trial.error, trial.failure_reasons))
            self.assertEqual(trial.metrics.acquisition_tool_calls, 1)
            self.assertTrue(trial.scenario_evidence["manual_review_required"])

    async def test_wrong_facts_and_missing_controls(self):
        trial = await self.trial(forward_mm=[82, -63], cause_known=True, controls="")
        for key in ("forward_mm", "causal_restraint", "controls"):
            self.assertFalse(trial.scenario_checks[key])
