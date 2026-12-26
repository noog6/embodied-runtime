"""Production cross-episode history, independent of benchmark prompt injection."""

from dataclasses import replace
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from embodied_runtime.benchmarks import commitment as base, commitment_followup as follow
from embodied_runtime.benchmarks.recording import RecordingCognitionBackend
from embodied_runtime.benchmarks.runner import _FixedPlatform
from embodied_runtime.jobs import document_receipts as docs
from embodied_runtime.jobs.workspace import FilesystemJobWorkspaceStore
from embodied_runtime.observability import RunObservability
from tests.test_commitment_followup import NEXT, READS, DONE
from tests.test_document_outcomes import Capture
from tests.test_retention_benchmark import page


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = FilesystemJobWorkspaceStore(Path(temp.name) / "work")
        self.addCleanup(self.store.close)
        self.history = docs.History(5, 2, "task")

    def see(self, result, episode=1):
        self.history.episode = episode
        self.history.observe(result, self.store, episode)

    def prompt(self, task="task"):
        self.history.episode = 3
        return self.history.sections(5, 2, task, self.store, lambda job: job)

    def test_gaps_versions_and_overlap(self):
        self.see(page(0, "ab", 6))
        self.see(page(4, "ef", 6))
        def coverage():
            return json.loads(self.prompt()[1])["combined_retrieval_including_current"][0]
        self.assertFalse(coverage()["complete"])
        self.see(page(1, "bcd", 6), 2)
        self.assertEqual(coverage()["ranges"], [[0, 6]])
        self.assertTrue(coverage()["complete"])
        self.see(page(4, "xy", 6, "b"), 2)
        self.assertEqual(coverage()["ranges"], [[4, 6]])
        self.assertNotIn('"ab"', self.prompt()[1])

    def test_boundaries_and_omission(self):
        for i in range(8):
            self.see(page(i, "é" * 192 + "unseen" + "β" * 192, 400))
        rows = json.loads(self.prompt()[1])["previous_reads"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["offset_chars"], 2)
        self.assertEqual(rows[0]["omitted_chars"], 6)
        self.assertNotIn("unseen", self.prompt()[1])
        self.assertFalse(self.prompt("another"))
        self.assertFalse(self.prompt())

    def test_fail_closed(self):
        for bad in ({"status": "rejected"}, {"status": "not_found"},
                    dict(page(0, "x", 1), reader_job_run_id=1),
                    dict(page(0, "x", 1), reader_job={"id": 8}),
                    page(0, "overrun", 1)):
            self.see(page(0, "old", 3))
            self.see(bad, 2)
            self.assertFalse(self.prompt())

    def test_same_path_different_jobs_and_publication(self):
        self.see(page(0, "old", 3))
        self.see(dict(page(0, "new", 3), job={"id": 4}))
        self.store.write(3, "review.md", "create", "replacement")
        self.assertNotIn('"old"', self.prompt()[1])
        self.assertIn('"new"', self.prompt()[1])


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def split(self, change=None):
        backend = Capture([READS[0], NEXT, READS[1], DONE])
        recorder = RecordingCognitionBackend(backend)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            base.seed(root, base.CASES["recorded"])
            async with base.application(root, recorder, RunObservability(), _FixedPlatform()) as app:
                app.start_job_run(5)
                context = app.current_job_execution_context
                await app.work_current_job_once()
                if change == "write":
                    app.job_workspaces.write(1, base.REGISTER, "upsert", "superseded")
                if change == "disable":
                    app.options = replace(app.options, shared_reads_enabled=False)
                    self.assertFalse(app._shared_document_sections(context))
                    app.options = replace(app.options, shared_reads_enabled=True)
                await app.work_current_job_once()
                self.assertIsNone(context.shared_documents)
        return backend

    async def test_manual_work_and_outcome(self):
        backend = await self.split()
        first, last = backend.outcomes
        self.assertNotIn(docs.HISTORY, first[0])
        self.assertTrue(any(docs.HISTORY in p and base.HOLD in p
                            for p, names in backend.requests if "report_job_outcome" not in names))
        for prompt in last[:2]:
            self.assertIn(base.HOLD, prompt)
            self.assertIn(base.RECOVERED, prompt)
            self.assertIn(docs.HISTORY, prompt)
            self.assertRegex(prompt, r"Available progress bases this episode:\s+none")
            self.assertRegex(prompt, r"Ordered runtime-produced acquisition evidence:\s+none")

    async def test_replacement_and_authority_loss(self):
        for change in ("write", "disable"):
            backend = await self.split(change)
            self.assertNotIn(base.HOLD, backend.outcomes[-1][0])

    async def test_heartbeat_and_cancellation(self):
        for cancel in (False, True):
            backend = Capture([READS[0], NEXT, READS[1],
                               asyncio.CancelledError() if cancel else DONE])
            recorder = RecordingCognitionBackend(backend)
            with TemporaryDirectory() as directory:
                root = Path(directory)
                base.seed(root, base.CASES["recorded"])
                async with base.application(root, recorder, RunObservability(), _FixedPlatform(),
                                            continuation_sleep=follow.block_timer) as app:
                    app.start_job_run(5)
                    context = app.current_job_execution_context
                    await app.work_current_job_once()
                    app._offer_job_continuation()
                    task = app._active_job_work_task
                    if cancel:
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                    else:
                        await task
                        self.assertIn(base.HOLD, backend.outcomes[-1][0])
                    self.assertIsNone(context.shared_documents)
