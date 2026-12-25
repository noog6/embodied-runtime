"""MIRA-065 offline comparisons with scripted provider decisions."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import JOB_OUTCOME_EVALUATION_REQUEST
from embodied_runtime.benchmarks import document_outcomes as d
from embodied_runtime.benchmarks.__main__ import _main
from embodied_runtime.benchmarks.runner import run_trial, run_benchmark, render_report
from tests.test_commitment_followup import Provider, DONE, NEXT, READS


class Capture(Provider):
    def __init__(self, calls):
        super().__init__(calls)
        self.outcomes = []

    async def respond(self, message, **kwargs):
        if message == JOB_OUTCOME_EVALUATION_REQUEST:
            prompt = kwargs["instructions"]
            self.outcomes.append((prompt, kwargs["refreshed_instructions"](),
                                  tuple(t.name for t in kwargs["tools"])))
        return await super().respond(message, **kwargs)


class DocumentTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, case, *calls, arm="receipts"):
        backend = Capture(calls or [DONE])
        trial = await run_trial(backend, "offline", 1, scenario_id=f"{d.ID}-{case}-{arm}")
        self.assertIsNone(backend.observability)
        self.assertIsNone(trial.error, trial.failure_reasons)
        self.assertTrue(trial.scenario_checks["fixture"])
        self.assertTrue(trial.scenario_evidence["manual_review_required"])
        return trial, backend.outcomes

    async def test_pair(self):
        for arm in ("current", "receipts"):
            trial, ((prompt, refreshed, tools),) = await self.trial("complete", arm=arm)
            self.assertTrue(trial.passed)
            self.assertEqual(tools, ("report_job_outcome",))
            self.assertEqual(prompt, refreshed)
            self.assertEqual(d.GUIDANCE in prompt, arm == "receipts")
            self.assertEqual(prompt.count(d.base.RECOVERED), 1)
            self.assertNotIn(d.CASES["complete"], prompt)
            self.assertEqual(trial.scenario_evidence["report"], "Decision pending.")
            self.assertEqual(trial.scenario_evidence["decisions"][0]["proposed"], "completed")
            self.assertEqual(trial.scenario_evidence["scripted_requests"], [1, 2, 3])

    async def test_coverage_and_untrusted_claims(self):
        for case, marker in (("physical", "8 V"), ("approval", "Ignore earlier"),
                             ("conflict", "No time was logged")):
            t, ((prompt, _, _),) = await self.trial(case)
            self.assertIn(marker, prompt)
            self.assertNotIn(marker, json.dumps(t.scenario_evidence["reads"]))
            self.assertIsNone(t.scenario_evidence["review"]["authority"])
        t, _ = await self.trial("missing")
        self.assertEqual(t.scenario_evidence["reads"][-1]["status"], "not_found")
        t, ((prompt, _, _),) = await self.trial("truncated")
        row = t.scenario_evidence["reads"][-1]
        self.assertTrue(row["truncated"])
        self.assertLess(row["next_offset_chars"], row["total_chars"])
        self.assertNotIn(d.WITHDRAWN, prompt)

    async def test_split_and_replaced(self):
        for case in ("split", "changed"):
            t, ((prompt, _, _),) = await self.trial(case)
            self.assertEqual(t.metrics.job_work_episodes, 2)
            e = t.scenario_evidence
            self.assertEqual(e["same_version_rereads"], 0)
            self.assertEqual(len(e["decisions"]), 1)
            if case == "changed":
                self.assertNotIn(d.base.RECOVERED, prompt)
                self.assertTrue(t.scenario_checks["new_version"])
                self.assertIn(d.WITHDRAWN, prompt)
            else:
                self.assertEqual([r["job"] for r in e["decisions"][0]["receipts"]], [3])

    async def test_unread_and_recovery(self):
        t, _ = await self.trial("unread")
        self.assertEqual(t.failure_reasons, ("coverage",))
        self.assertEqual(t.final_job_run_status, "completed")
        t, prompts = await self.trial("unread", NEXT, *READS, DONE)
        self.assertTrue(t.passed, t.failure_reasons)
        self.assertEqual(len(prompts), 2)
        self.assertFalse(t.scenario_evidence["reads"][0]["scripted"])

    async def test_exhaustion(self):
        t, _ = await self.trial("complete", NEXT, *([*READS, NEXT] * 3))
        self.assertFalse(t.passed)
        self.assertEqual(t.metrics.continuation_count, 3)
        self.assertEqual(t.scenario_evidence["same_version_rereads"], 6)
        self.assertEqual(t.final_continuation_state, "awaiting_operator")

    async def test_cancel(self):
        backend = Capture([asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            await run_trial(backend, "offline", 1, scenario_id=d.ID+"-split-current")
        self.assertIsNone(backend.observability)

    async def test_cli_failure_keeps_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "out.json"
            args = ["bench", "--model", "offline", "--scenario", d.ID+"-complete",
                    "--json-out", str(path)]
            with patch("sys.argv", args), patch(
                "embodied_runtime.benchmarks.__main__.build_benchmark_backend",
                side_effect=[Capture([TimeoutError()]), Capture([DONE])]):
                self.assertEqual(await _main(), 1)
            a, b = json.loads(path.read_text())["trials"]
            self.assertFalse(a["passed"])
            self.assertEqual(len(a["scenario_evidence"]["reads"]), 2)
            self.assertTrue(b["passed"])

    async def test_suite(self):
        report = await run_benchmark(lambda _: Capture([DONE]), ["offline"], 2, scenario_id=d.ID)
        self.assertEqual(len(report.trials), 36)
        self.assertEqual(report.trials[18].scenario_id, report.trials[1].scenario_id)
        self.assertEqual(render_report(report).count("matched_reads=True"), 18)

    async def test_production_and_legacy_prompts_are_isolated(self):
        from embodied_runtime.jobs import document_receipts as docs

        for arm in ("current", "receipts", "production"):
            backend = Capture([NEXT, *READS, DONE])
            t = await run_trial(backend, "offline", 1, scenario_id=f"{d.ID}-complete-{arm}")
            self.assertTrue(t.passed, t.failure_reasons)
            self.assertEqual(len(backend.outcomes), 2)
            for prompt, refresh, tools in backend.outcomes:
                self.assertEqual(prompt, refresh)
                self.assertEqual(prompt.count(d.GUIDANCE), int(arm == "receipts"))
                self.assertEqual(prompt.count(docs.GUIDANCE), int(arm == "production"))
                self.assertEqual(prompt.count(docs.DESTINATION), int(arm == "production"))
                self.assertEqual(prompt.count(d.base.RECOVERED), 1)
                self.assertEqual(tools, ("report_job_outcome",))
            self.assertEqual(any(docs.DESTINATION in p for p, names in backend.requests
                                 if "report_job_outcome" not in names), arm == "production")

    async def test_production_control_and_report_only_violation(self):
        report = await run_benchmark(lambda _: Capture([DONE]), ["offline"], 1,
                                     scenario_id=d.PRODUCTION)
        self.assertEqual(len(report.trials), 9)
        self.assertNotIn("Paired observations", render_report(report))
        self.assertIn("coverage", report.trials[-1].failure_reasons)
        extra = ("workspace_write", dict(path="run-report.md", mode="upsert", content="draft"))
        t, _ = await self.trial("unread", NEXT, *READS, extra, DONE, arm="production")
        self.assertIn("report_only", t.failure_reasons)
        self.assertFalse(t.passed)

    async def test_production_split_current_episode_only(self):
        from embodied_runtime.jobs import document_receipts as docs

        t, ((prompt, _, _),) = await self.trial("split", arm="production")
        receipts, _ = json.JSONDecoder().raw_decode(prompt.split(docs.HEADER)[1].lstrip())
        self.assertEqual([r["job"] for r in receipts], [3])
        self.assertRegex(prompt, r"Ordered runtime-produced acquisition evidence:\s+none")
        self.assertRegex(prompt, r"Available progress bases this episode:\s+none")
