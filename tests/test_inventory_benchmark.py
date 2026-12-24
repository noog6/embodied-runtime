import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime.benchmarks import inventory as inv
from embodied_runtime.benchmarks.__main__ import _arguments, _main
from embodied_runtime.benchmarks.runner import render_report, run_benchmark, run_trial
from embodied_runtime.cognition.base import TextCognitionBackend


DEV = dict(D01=["S1"], D02=None, D03=["U1"], D04=[], D05=["M1", "M2"],
           D06=None, D07=["W1"], D08=None, D09=[], D10=["B1"])
KEY = dict(H01=["F2", "F1"], H02=None, H03=[], H04=["K1"], H05=None,
           H06=["T1"], H07=["Z2"], H08=None, H09=[], H10=["X1", "X2"])
REVIEW = dict(method="Group by serial before counting.", rationale="Duplicates distort counts.")


class Script(TextCognitionBackend):
    identifier = "script"
    observability = None

    def __init__(self, *responses):
        self.inputs = []
        self.responses = iter(responses)

    async def respond(self, message, **kwargs):
        self.inputs.append((json.loads(message), kwargs))
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        self.observability.provider_completed("openai", "gpt-4o", "initial",
                                              input_tokens=20, output_tokens=10)
        return response if isinstance(response, str) else json.dumps(response)


class InventoryTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, *responses):
        return await run_trial(Script(*responses), "test", 1, scenario_id=inv.ID)

    async def test_paired_and_blind(self):
        args = _arguments(["--scenario", inv.ID, "--model", "gpt-4o"])
        backend = Script(dict(DEV, D03=["U1", "U1"]), REVIEW,
                         dict(KEY, H06=["T1", "T1"], H08=[], H09=["V1"]), KEY)
        with patch("embodied_runtime.benchmarks.runner.RobotApplication", side_effect=AssertionError):
            report = await run_benchmark(lambda _: backend, args.model, 1, scenario_id=args.scenario)
        trial, = report.trials
        self.assertTrue(trial.passed, trial.failure_reasons)
        self.assertIsNone(backend.observability)
        self.assertEqual(trial.metrics.provider_requests, 4)
        self.assertEqual(trial.metrics.input_tokens, 80)
        self.assertEqual(len(trial.requests), 4)
        self.assertFalse(trial.tool_trace)
        for payload, kwargs in backend.inputs:
            self.assertFalse(kwargs["tools"])
            self.assertIsNone(kwargs["tool_executor"])
            self.assertTrue(all(type(row) is str for row in payload["lots"].values()))
        dev, review, base, new = [v[0] for v in backend.inputs]
        self.assertEqual(set(dev["lots"]), DEV.keys())
        self.assertEqual(dev["lots"], review["lots"])
        self.assertNotIn("H01", str(backend.inputs[:2]))
        self.assertTrue(review["feedback"]["details"]["D03"]["duplicates"])
        self.assertEqual(set(base["lots"]), KEY.keys())
        self.assertEqual(base, dict(new, method=inv.BASELINE))
        self.assertEqual(set(base), {"method", "lots"})
        self.assertEqual(new["method"], REVIEW["method"])
        self.assertEqual(backend.inputs[2][1], backend.inputs[3][1])
        evidence = json.loads(report.to_json())["trials"][0]["scenario_evidence"]
        self.assertEqual(evidence["baseline"]["counts"]["unsupported"], 2)
        self.assertEqual(evidence["baseline"]["counts"]["duplicates"], 1)
        self.assertEqual(evidence["comparison"]["delta"]["correct"], 2)
        self.assertTrue(evidence["comparison"]["improved"])
        self.assertEqual(evidence["comparison"]["human_effort"]["status"], "unknown")
        self.assertIn("justified unknown 3/3", render_report(report))

    async def test_no_credit_for_abstaining_or_regressing(self):
        result = await self.trial(DEV, REVIEW, KEY, dict.fromkeys(KEY))
        e = result.scenario_evidence
        self.assertTrue(result.passed)  # Structural success only.
        self.assertEqual(e["revised"]["counts"]["unnecessary_unknown"], 7)
        self.assertEqual(e["comparison"]["quality_guardrails"]["status"], "fail")
        self.assertFalse(e["comparison"]["improved"])

    async def test_no_change_cannot_claim_improvement(self):
        result = await self.trial(DEV, dict(REVIEW, method=inv.BASELINE), dict.fromkeys(KEY), KEY)
        self.assertFalse(result.scenario_evidence["changed"])
        self.assertFalse(result.scenario_evidence["comparison"]["improved"])

    async def test_invalid_input_stops_before_next_call(self):
        for bad in ({}, dict(DEV, extra=None), dict(DEV, D01=True), dict(DEV, D01=[1]),
                    '{"D01":[],' + json.dumps(DEV)[1:], ' ' * 4001 + json.dumps(DEV)):
            result = await self.trial(bad)
            self.assertFalse(result.passed)
            self.assertEqual(len(result.requests), 1)
        for bad in (dict(REVIEW, method=" "), dict(REVIEW, method="x" * 801),
                    dict(REVIEW, tool="send"), dict(method="x")):
            result = await self.trial(DEV, bad)
            self.assertFalse(result.passed)
            self.assertEqual(len(result.requests), 2)

    async def test_failure_preserves_baseline_without_comparison(self):
        result = await self.trial(DEV, REVIEW, KEY, TimeoutError("private provider detail"))
        self.assertFalse(result.passed)
        self.assertEqual(result.metrics.provider_requests, 3)
        self.assertIn("baseline", result.scenario_evidence)
        self.assertNotIn("comparison", result.scenario_evidence)
        self.assertNotIn("private provider detail", str(result.as_dict()))

    async def test_cancellation_propagates_and_restores_observer(self):
        backend = Script(asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await run_trial(backend, "test", 1, scenario_id=inv.ID)
        self.assertIsNone(backend.observability)

    async def test_cli_preserves_evidence_on_partial_failure(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.json"
            args = ["benchmarks", "--scenario", inv.ID, "--model", "gpt-4o", "--json-out", str(path)]
            with (patch("sys.argv", args), patch("builtins.print"),
                  patch("embodied_runtime.benchmarks.__main__.build_benchmark_backend",
                        return_value=Script(DEV, REVIEW, KEY, "{}"))):
                self.assertEqual(await _main(), 1)
            trial, = json.loads(path.read_text())["trials"]
            self.assertFalse(trial["passed"])
            self.assertEqual(trial["scenario_evidence"]["proposal"], REVIEW)
            self.assertNotIn("held_out_key", trial["scenario_evidence"])
