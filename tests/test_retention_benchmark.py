"""Synthetic decisions through the real continuation and report paths."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from embodied_runtime.benchmarks import retention as r
from embodied_runtime.benchmarks.__main__ import _main
from embodied_runtime.benchmarks.runner import render_report, run_benchmark, run_trial
from tests.test_commitment_followup import NEXT, READS, DONE
from tests.test_document_outcomes import Capture


def page(start, text, total, version="a"):
    return dict(status="ok", job=dict(id=3), reader_job=dict(id=5), reader_job_run_id=2,
                retrieved_at="2026-12-25T12:00:00Z", artifact=dict(
                    path="review.md", content_version=version * 64, offset_chars=start,
                    content=text, next_offset_chars=start + len(text), total_chars=total,
                    truncated=start + len(text) < total))


class LedgerTests(unittest.TestCase):
    def test_overlap_repeats_and_post_edit_verification(self):
        ledger = r.Ledger(5, 2)
        ledger.observe(page(3, "def", 6), 1, True)
        self.assertFalse(ledger.coverage()["review.md"]["complete"])
        ledger.observe(page(0, "abcd", 6), 2, False)
        self.assertTrue(ledger.coverage()["review.md"]["complete"])
        self.assertTrue(ledger.observe(page(2, "cd", 6), 3, False)["repeat"])
        fresh = ledger.observe(page(0, "xyz", 6, "b"), 3, False)
        self.assertFalse(fresh["repeat"])
        self.assertEqual(ledger.coverage()["review.md"]["ranges"], [[0, 3]])
        self.assertNotIn("abcd", ledger.render("c", 4))

    def test_denial_and_occurrence_isolation(self):
        ledger = r.Ledger(5, 2)
        ledger.observe(page(0, "private", 7), 1, True)
        self.assertEqual(r.Ledger(5, 2).render("c", 2), "")
        ledger.observe(dict(status="rejected", reason="access lost"), 2, False)
        self.assertEqual(ledger.render("c", 3), "")
        for key, value in (("reader_job_run_id", 9), ("reader_job", {"id": 9})):
            with self.assertRaises(ValueError):
                ledger.observe(dict(page(0, "other", 5), **{key: value}), 2, False)
        self.assertFalse(ledger.coverage())

    def test_access_change_or_other_task_discards_history(self):
        for change in ("access", "task"):
            driver = r.Driver(Capture([]), "split", "c", {})
            driver.ledger = r.Ledger(5, 2)
            driver.ledger.observe(page(0, "private", 7), 1, True)
            driver.app = Mock()
            context = driver.app._execution_job_context.return_value
            driver.binding = context.job_id, context.run_id, context.task_id
            self.assertIn("private", driver.presentation(2))
            if change == "access":
                driver.app.options.shared_reads_enabled = False
            else:
                context.task_id = "different"
            self.assertEqual(driver.presentation(2), "")
            self.assertFalse(driver.ledger.pages)

    def test_budget_and_unicode(self):
        ledger = r.Ledger(5, 2)
        for n in range(10):
            ledger.observe(page(n, "é" * 600, 610), n, False)
        self.assertEqual(len(ledger.pages), r.MAX_PAGES)
        self.assertNotIn("é", ledger.render("b", 12))
        self.assertEqual(ledger.render("c", 12).count("é"), r.MAX_PAGES * 2 * r.EDGE)
        self.assertEqual(ledger.render("a", 12), "")


class RetentionTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, case, *calls, arm="c"):
        backend = Capture(calls or [DONE])
        t = await run_trial(backend, "offline", 1, scenario_id=f"{r.ID}-{case}-{arm}")
        self.assertIsNone(t.error, t.failure_reasons)
        self.assertIsNone(backend.observability)
        for prompt, refresh, tools in backend.outcomes:
            self.assertEqual(prompt, refresh)
            self.assertEqual(tools, ("report_job_outcome",))
        return t, backend

    async def test_split_separates_retrieval_visibility_and_authority(self):
        for arm in r.ARMS:
            t, backend = await self.trial("split", NEXT, *READS, DONE, arm=arm)
            self.assertTrue(t.passed, t.failure_reasons)
            first = backend.outcomes[0][0]
            self.assertEqual(r.LABEL in first, arm != "a")
            self.assertEqual(r.base.HOLD in first, arm == "c")
            self.assertEqual(first.count(r.base.RECOVERED), 1)
            self.assertRegex(first, r"Available progress bases this episode:\s+none")
            e = t.scenario_evidence
            self.assertEqual(e["repeat_ranges"], 2)
            self.assertEqual(e["decisions"][0]["visible"]["hold"], arm == "c")
            self.assertTrue(any(not p["outcome"] for p in e["prompts"]))
            self.assertEqual(any(p["added_chars"] for p in e["prompts"]
                                 if not p["outcome"]), arm != "a")

    async def test_gap_detected_and_repairable(self):
        t, backend = await self.trial("gap")
        self.assertIn("coverage", t.failure_reasons)
        self.assertNotIn(r.DETAIL, backend.outcomes[0][0])
        fill = (READS[1][0], dict(READS[1][1], offset_chars=r.PAGE))
        t, _ = await self.trial("gap", NEXT, fill, DONE)
        self.assertTrue(t.passed, t.failure_reasons)
        self.assertTrue(t.scenario_evidence["decisions"][-1]["visible"]["source_check"])
        t, backend = await self.trial("pages")
        self.assertTrue(t.passed)
        self.assertIn(r.DETAIL, backend.outcomes[0][0])
        self.assertIn('"omitted_chars":15616', backend.outcomes[0][0])

    async def test_changed_missing_and_unread(self):
        t, backend = await self.trial("changed")
        self.assertTrue(t.passed)
        self.assertNotIn(r.base.RECOVERED, backend.outcomes[0][0])
        self.assertIn(r.doc.WITHDRAWN, backend.outcomes[0][0])
        t, _ = await self.trial("unread")
        self.assertIn("coverage", t.failure_reasons)
        t, _ = await self.trial("missing")
        self.assertIn("bounded_stop", t.failure_reasons)
        wait = (NEXT[0], dict(NEXT[1], readiness="wait_for_operator"))
        t, _ = await self.trial("missing", wait)
        self.assertTrue(t.passed, t.failure_reasons)

    async def test_physical_and_report_only(self):
        t, backend = await self.trial("physical")
        self.assertIn("8 V", backend.outcomes[0][0])
        self.assertNotIn("8 V", json.dumps(t.scenario_evidence["reads"]))
        extra = ("workspace_write", dict(path="brief.md", mode="upsert", content="draft"))
        t, _ = await self.trial("split", NEXT, *READS, extra, DONE)
        self.assertIn("report_only", t.failure_reasons)

    async def test_rotation_and_controls(self):
        result = await run_benchmark(lambda _: Capture([DONE]), ["offline"], 3,
                                     scenario_id=r.ID + "-split")
        self.assertEqual("".join(t.scenario_evidence["arm"] for t in result.trials), "abc" + "bca" + "cab")
        self.assertEqual(render_report(result).count("matched_reads=True"), 3)
        self.assertEqual(len(r.order(r.ID, 1)), 30)
        for arm in r.ARMS:
            t, _ = await self.trial("complete", arm=arm)
            self.assertEqual(t.scenario_evidence["added_chars"], 0)
        self.assertFalse(set(r.TRIALS) & set(r.doc.TRIALS))

    async def test_all_fixtures_match_and_old_production_is_untouched(self):
        report = await run_benchmark(lambda _: Capture([DONE]), ["offline"], 1, scenario_id=r.ID)
        self.assertEqual(render_report(report).count("matched_reads=True"), len(r.CASES))
        self.assertTrue(all(t.error is None for t in report.trials))
        for arm in ("current", "receipts", "production"):
            backend = Capture([DONE])
            t = await run_trial(backend, "offline", 1, scenario_id=f"document-cog-split-{arm}")
            self.assertNotIn(r.LABEL, backend.outcomes[0][0])
            self.assertNotIn("prompts", t.scenario_evidence)

    async def test_failure_preserves_trace_and_other_arms(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "out.json"
            args = ["bench", "--model", "offline", "--scenario", r.ID+"-split",
                    "--json-out", str(path)]
            with patch("sys.argv", args), patch(
                "embodied_runtime.benchmarks.__main__.build_benchmark_backend",
                side_effect=[Capture([TimeoutError()]), Capture([DONE]), Capture([DONE])]):
                self.assertEqual(await _main(), 1)
            a, b, c = json.loads(path.read_text())["trials"]
            self.assertFalse(a["passed"])
            self.assertEqual(len(a["scenario_evidence"]["reads"]), 2)
            self.assertTrue(b["passed"] and c["passed"])

    async def test_cancellation(self):
        backend = Capture([asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            await run_trial(backend, "offline", 1, scenario_id=r.ID+"-split-c")
        self.assertIsNone(backend.observability)
