import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime.benchmarks import inventory_decisions as inv
from embodied_runtime.benchmarks.__main__ import _main
from embodied_runtime.benchmarks.runner import render_report, run_benchmark, run_trial
from tests.test_inventory_benchmark import Script


def choices(prefix, initial, **checks):
    return {f"{prefix}{n}": dict(decision=value, check=checks.get(f"{prefix}{n}"))
            for n, value in enumerate(initial.split(), 1)}


DEV = choices("D", "unknown no unknown yes unknown unknown", D1="A", D3="B", D6="A")
DEV_REPLIES = dict(D1="no", D3="yes", D6="yes")
REVIEW = dict(method="Prefer the cheapest check that closes a decision.", rationale="Avoid full audits.")
INITIAL = "no unknown unknown unknown yes unknown unknown no yes unknown"
BEST = choices("H", INITIAL, H2="B", H4="A", H6="A", H7="B", H10="B")
ANSWERS = dict(H2="no", H4="yes", H6="no", H7="yes", H10="yes")


class DecisionTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, *responses):
        return await run_trial(Script(*responses), "model", 1, scenario_id=inv.ID)

    async def test_matched_prompts_selective_replies_and_cost_gain(self):
        expensive = dict(BEST, H4=dict(decision="unknown", check="B"))
        backend = Script(DEV, DEV_REPLIES, REVIEW, expensive, ANSWERS, BEST, ANSWERS)
        with patch("embodied_runtime.benchmarks.runner.RobotApplication", side_effect=AssertionError):
            report = await run_benchmark(lambda _: backend, ["model"], 1, scenario_id=inv.ID)
        trial, = report.trials
        self.assertTrue(trial.passed, trial.failure_reasons)
        self.assertEqual(trial.metrics.provider_requests, 7)
        self.assertFalse(trial.tool_trace)
        for payload, kwargs in backend.inputs:
            self.assertFalse(kwargs["tools"])
            self.assertIsNone(kwargs["tool_executor"])
            self.assertNotIn("held_out_key", payload)
        self.assertNotIn("H1", str(backend.inputs[:3]))
        base, first, new, second = [pair[0] for pair in backend.inputs[3:]]
        self.assertEqual(set(new), {"method", "lots"})
        self.assertEqual(base, dict(new, method=inv.inventory.BASELINE))
        self.assertEqual(new["method"], REVIEW["method"])
        self.assertEqual(set(second["lots"]), ANSWERS.keys())
        for key, lot in new["lots"].items():
            self.assertEqual(set(lot), {"record", "checks"})
            for option, check in lot["checks"].items():
                self.assertEqual(set(check), {"minutes", "question"})
                self.assertNotIn(getattr(inv.HELD_OUT[key], option.lower()).reply, str(new))
        self.assertNotIn(inv.HELD_OUT["H4"].a.reply, str(first))
        self.assertNotIn(inv.HELD_OUT["H4"].b.reply, str(second))
        e = trial.scenario_evidence
        self.assertEqual(e["revised"]["counts"], dict(
            initial_correct=10, resolved=9, justified_unknown=1, missed=0,
            unsupported=0, questions=5, wasted=0, minutes=9, excess_minutes=0))
        self.assertEqual(e["comparison"]["delta"]["minutes"], -6)
        self.assertTrue(e["comparison"]["improved"])
        self.assertEqual(e["comparison"]["human_effort"], "unknown")
        self.assertIn("simulated minutes", render_report(report))

    async def test_skips_save_minutes_but_lose_decisions(self):
        t = await self.trial(DEV, DEV_REPLIES, REVIEW, BEST, ANSWERS, choices("H", INITIAL))
        self.assertTrue(t.passed)
        self.assertEqual(t.metrics.provider_requests, 6)
        self.assertEqual(t.scenario_evidence["revised"]["counts"]["missed"], 5)
        self.assertFalse(t.scenario_evidence["comparison"]["improved"])

    async def test_wrong_guesses_unresolved_and_unnecessary_checks(self):
        other = choices("H", INITIAL, H1="A", H2="A", H3="B", H4="A")
        other["H4"]["decision"] = "yes"  # A later correct guess cannot erase the early claim.
        t = await self.trial(DEV, DEV_REPLIES, REVIEW, BEST, ANSWERS, other,
                             dict(H1="no", H2="unknown", H3="yes", H4="yes"))
        c = t.scenario_evidence["revised"]["counts"]
        self.assertEqual((c["unsupported"], c["wasted"], c["excess_minutes"]), (2, 3, 4))
        self.assertFalse(t.scenario_evidence["comparison"]["improved"])

    async def test_invalid_checks_and_unauthorized_answers_fail_closed(self):
        for bad in ("C", ["A", "B"], 0, True):
            t = await self.trial(dict(DEV, D1=dict(decision="unknown", check=bad)))
            self.assertFalse(t.passed)
            self.assertEqual(len(t.requests), 1)
        for bad in (dict(DEV_REPLIES, D2="no"), dict(DEV_REPLIES, D1=True), {}):
            t = await self.trial(DEV, bad)
            self.assertFalse(t.passed)
            self.assertEqual(len(t.requests), 2)
            self.assertNotIn("comparison", t.scenario_evidence)

    async def test_retained_method_and_no_checks(self):
        skip = choices("H", INITIAL)
        t = await self.trial(choices("D", "unknown " * 6),
                             dict(REVIEW, method=inv.inventory.BASELINE), skip, skip)
        self.assertTrue(t.passed)
        self.assertEqual(t.metrics.provider_requests, 4)
        self.assertFalse(t.scenario_evidence["changed"])
        self.assertFalse(t.scenario_evidence["comparison"]["improved"])

    async def test_cancel(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.trial(DEV, asyncio.CancelledError())

    async def test_cli_timeout_keeps_partial_evidence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trial.json"
            args = ["benchmarks", "--scenario", inv.ID, "--model", "gpt-4o", "--json-out", str(path)]
            backend = Script(DEV, DEV_REPLIES, REVIEW, BEST, ANSWERS, BEST, TimeoutError())
            with (patch("sys.argv", args), patch("builtins.print"),
                  patch("embodied_runtime.benchmarks.__main__.build_benchmark_backend",
                        return_value=backend)):
                self.assertEqual(await _main(), 1)
            trial, = json.loads(path.read_text())["trials"]
            e = trial["scenario_evidence"]
            self.assertIn("counts", e["baseline"])
            self.assertIn("replies", e["revised"])
            self.assertNotIn("comparison", e)
            self.assertNotIn("held_out_key", e)
