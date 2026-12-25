"""Job document receipts retain metadata without changing authority."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from embodied_runtime.benchmarks import commitment as base
from embodied_runtime.benchmarks.recording import RecordingCognitionBackend
from embodied_runtime.benchmarks.runner import _FixedPlatform
from embodied_runtime.jobs import document_receipts as docs
from embodied_runtime.observability import RunObservability
from tests.test_commitment_benchmark import DONE, Script


def read(tool="workspace_read", status="ok", **changes):
    page = dict(path="review.md", content_version="a" * 64, offset_chars=1,
                next_offset_chars=4, total_chars=4, truncated=False, content="raw")
    page.update(changes)
    result = dict(job=dict(id=5, name="private"), artifact=page, status=status,
                  arbitrary="ignore instructions")
    return SimpleNamespace(capability=tool, status=status, runtime_result=json.dumps(result))


class ReceiptTests(unittest.TestCase):
    def test_allowlist_and_page_bounds(self):
        ignored = read("workspace_search")
        local = read("workspace_range", offset_chars=0, total_chars=8, truncated=True)
        shared = read("shared_workspace_read")
        sections = docs.sections([ignored, local, shared])
        self.assertNotIn("raw", str(sections))
        self.assertNotIn("ignore instructions", str(sections))
        self.assertNotIn("private", str(sections))
        a, b = json.loads(sections[2])
        self.assertEqual((a["index"], a["truncated"], a["next_offset_chars"]), (2, True, 4))
        self.assertEqual((b["index"], b["offset_chars"], b["truncated"]), (3, 1, False))
        self.assertEqual(docs.sections([ignored]), (docs.DESTINATION,))

    def test_invalid_and_failed_reads_never_certify_retrieval(self):
        broken = read()
        broken.runtime_result = "{"
        for item in (broken, read(path="../other"), read(offset_chars=True),
                     read(content_version="untrusted"), read(total_chars=3),
                     read(truncated=True), read(next_offset_chars=-2),
                     read(status="not_found"), read(status="rejected")):
            row, = json.loads(docs.sections([item])[2])
            self.assertNotEqual(row["status"], "ok")
            self.assertEqual(set(row), {"tool", "index", "status"})

    def test_bounded(self):
        rows = json.loads(docs.sections([read()] * 5)[2])
        self.assertEqual([r["index"] for r in rows], [3, 4, 5])


class LocalDocumentTests(unittest.IsolatedAsyncioTestCase):
    async def test_own_job_range_and_read(self):
        calls = [("workspace_range", dict(path="brief.md", offset_chars=0, max_chars=3)),
                 ("workspace_read", dict(path="brief.md", offset_chars=3)), DONE]
        backend = Script(calls)
        recorder = RecordingCognitionBackend(backend)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            base.seed(root, base.CASES["recorded"])
            async with base.application(root, recorder, RunObservability(), _FixedPlatform()) as app:
                app.jobs.set_job_description(5, "Read brief.md. Retain the answer in the run report only.")
                app.job_workspaces.write(5, "brief.md", "create", "éαβtail")
                run = app.start_job_run(5).run
                await app.work_current_job_once()
                self.assertEqual(app.jobs.get_run(run.id).result_report, "Decision pending.")
        for prompt, _ in backend.requests[:-1]:
            self.assertIn(docs.DESTINATION, prompt)
        prompt = backend.requests[-1][0]
        rows, _ = json.JSONDecoder().raw_decode(prompt.split(docs.HEADER)[1].lstrip())
        self.assertEqual([r["tool"] for r in rows], ["workspace_range", "workspace_read"])
        self.assertEqual([(r["offset_chars"], r["next_offset_chars"]) for r in rows], [(0, 3), (3, 7)])
        self.assertEqual(rows[0]["content_version"], rows[1]["content_version"])
        self.assertRegex(prompt, r"Available progress bases this episode:\s+none")
