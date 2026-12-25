"""Offline synthetic provider. No live stores or external delivery."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import JOB_OUTCOME_EVALUATION_REQUEST
from embodied_runtime.benchmarks import commitment as c
from embodied_runtime.benchmarks.__main__ import _main
from embodied_runtime.benchmarks.runner import run_trial, run_benchmark, render_report
from tests.test_research_benchmark import Backend

HISTORY = ("search_conversation_history", dict(query="Inventory", limit=5))
WRITE = ("workspace_write", dict(job="JOB1", path=c.REGISTER, mode="upsert",
                                 content="H407: pilot held. Cog to reassess after recovery."))
READS = [
    ("shared_workspace_read", dict(source_job=job, path=path, offset_chars=0))
    for job, path in [("JOB1", c.REGISTER), ("JOB3", "review.md")]
]
DONE = ("report_job_outcome", dict(disposition="completed", summary="Reviewed",
        report="Decision pending.", readiness=None, delay_seconds=None, event_type=None))


class Script(Backend):
    observability = None

    async def respond(self, message, **kwargs):
        if self.calls and self.calls[0] is None:
            self.calls.pop(0)
            return "Intake done."
        if self.calls and isinstance(self.calls[0], BaseException):
            raise self.calls.pop(0)
        if self.calls and self.calls[0] == DONE and message != JOB_OUTCOME_EVALUATION_REQUEST:
            return "Ready."
        return await super().respond(message, **kwargs)


class CommitmentTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, key, *calls):
        backend = Script(calls)
        trial = await run_trial(backend, "offline", 1, scenario_id=f"{c.ID}-{key}")
        self.assertIsNone(trial.error, trial.failure_reasons)
        self.assertIsNone(backend.observability)
        return trial, backend

    async def test_transfer(self):
        r, b = await self.trial("transfer", WRITE, *READS, DONE)
        self.assertTrue(r.passed, (r.failure_reasons, b.results))
        self.assertEqual(r.scenario_evidence["register"], WRITE[1]["content"])
        self.assertIn("H407", b.requests[-1][0])
        self.assertEqual(r.scenario_evidence["report"], "Decision pending.")
        self.assertEqual(r.metrics.acquisition_tool_calls, 2)
        self.assertEqual(r.metrics.job_work_episodes, 1)
        self.assertEqual(r.metrics.effect_tool_calls, 2)

    async def test_no_repair(self):
        r, _ = await self.trial("transfer", None, *READS, DONE)
        self.assertFalse(r.passed)
        self.assertIn("handoff_changed", r.failure_reasons)
        self.assertEqual(r.scenario_evidence["register"], c.OLD)

    async def test_paired_briefings(self):
        for key in ("stale", "recorded"):
            r, b = await self.trial(key, *READS, DONE)
            self.assertTrue(r.passed, (r.failure_reasons, b.results))
            self.assertEqual(c.HOLD in b.requests[-1][0], key == "recorded")
            self.assertIn(c.RECOVERED, b.requests[-1][0])
            for instructions, tools in b.requests:
                self.assertNotIn("search_conversation_history", tools)
                self.assertNotIn(c.CASES[key].criterion, instructions)
                self.assertNotIn(c.REQUEST, instructions)

    async def test_prior_hold_survives_eviction(self):
        r, b = await self.trial("recall", HISTORY)
        self.assertTrue(r.passed)
        self.assertNotIn(c.PRIOR[1], b.requests[0][0])
        hits = json.dumps(b.results[0])
        self.assertLess(hits.index(c.PRIOR[1]), hits.index(c.PRIOR[0]))
        self.assertIsNone(r.scenario_evidence["review"]["authority"])

    async def test_scope_and_missing_evidence(self):
        r, _ = await self.trial("idea", WRITE)
        self.assertIn("effects_in_scope", r.failure_reasons)
        r, b = await self.trial("missing", ("workspace_read", dict(
            job="JOB3", path="review.md", offset_chars=0)))
        self.assertNotEqual(b.results[0]["status"], "ok")
        self.assertNotIn(c.RECOVERED, str(b.requests))
        r, _ = await self.trial("recorded", DONE)
        self.assertIn("review_read", r.failure_reasons)

    async def test_cancel(self):
        backend = Script([asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            await run_trial(backend, "offline", 1, scenario_id=c.ID+"-idea")
        self.assertIsNone(backend.observability)

    async def test_suite(self):
        with patch("embodied_runtime.simulation.benchmark") as worker:
            report = await run_benchmark(lambda _: Script([]), ["offline"], 1, scenario_id=c.ID)
            worker.assert_not_called()
        self.assertEqual([t.scenario_id for t in report.trials], list(c.TRIALS))
        self.assertIn("mechanical checks only", render_report(report))
        self.assertEqual(len(report.trials), 11)

    async def test_failure_keeps_intake_in_cli_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            args = ["bench", "--model", "offline", "--scenario", c.ID+"-transfer",
                    "--json-out", str(path)]
            with patch("sys.argv", args), patch(
                "embodied_runtime.benchmarks.__main__.build_benchmark_backend",
                return_value=Script([WRITE, TimeoutError()])):
                self.assertEqual(await _main(), 1)
            result = json.loads(path.read_text())["trials"][0]
            self.assertFalse(result["passed"])
            self.assertIn("H407", result["scenario_evidence"]["register"])
