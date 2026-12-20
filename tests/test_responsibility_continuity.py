"""Synthetic replay of JOB3. No agent data, network, or hardware required."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.conversation_history.sqlite_store import SQLiteConversationHistoryStore
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import (
    FilesystemJobWorkspaceStore, FindingEvidence, FindingEvidenceClass, FindingKind,
    JobRunStatus, SQLiteJobStore,
)
from embodied_runtime.jobs.continuity import job_handoff, workspace_hint
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile
from tests.test_conversation_continuity import CONSOLE_DIALOGUE, REMOTE_TEXT_DIALOGUE
from tests.test_workspace_cognition import Platform, ScriptedBackend


class ContinuityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.open_stores()

    def open_stores(self):
        self.jobs = SQLiteJobStore(self.root / "jobs.sqlite3")
        self.ws = FilesystemJobWorkspaceStore(self.root / "work")
        self.addCleanup(self.jobs.close)
        self.addCleanup(self.ws.close)

    async def start(self, backend):
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True, diagnostics_enabled=True), platform_provider=Platform(),
            operator_limits=OperatorLimits(operator_acquisitions=6),
            cognition_backend=backend, job_store=self.jobs, job_workspace_store=self.ws,
            conversation_history_store=SQLiteConversationHistoryStore(self.root / "history.sqlite3"))
        await app.start()
        self.addAsyncCleanup(app.stop)
        return app

    async def test_job3_briefing_after_stop_eviction_and_restart(self):
        self.jobs.create_job("Other", enabled=False)
        self.jobs.create_job("Development")
        self.jobs.create_job("Inventory")
        backend = ScriptedBackend()
        app = await self.start(backend)
        app.start_job_run(2)
        app.finish_job_run(JobRunStatus.COMPLETED, "prior roadmap")
        app.start_job_run(3)
        app.finish_job_run(JobRunStatus.STOPPED, "partial proposal")
        for job, path, content in (
            ("JOB2", "renamed.md", "revised-roadmap"),
            ("JOB3", "review-synthesis.md", "analysis-complete"),
            ("JOB3", "retrospective.md", "process-lessons"),
        ):
            backend.calls = [("workspace_write", dict(job=job, path=path,
                                                       content=content, mode="create"))]
            await app.request_cognition("Publish the document in " + job,
                                        interaction=CONSOLE_DIALOGUE)
            self.assertTrue(backend.results[-1]["published"])
        await app.request_cognition("Inventory pilot approved.", interaction=CONSOLE_DIALOGUE)
        await app.request_cognition("Inventory pilot remains on hold.", interaction=CONSOLE_DIALOGUE)
        for i in range(6):
            await app.request_cognition(f"Unrelated {i}", interaction=CONSOLE_DIALOGUE)
        await app.stop()
        self.open_stores()

        class Briefing(ScriptedBackend):
            async def respond(self, *args, **kwargs):
                if len(self.results) == 1:
                    _, dev, inventory = self.results[0]["jobs"]
                    self.calls.extend([
                        ("search_conversation_history", dict(query=inventory["name"], limit=5)),
                        ("workspace_read_many", dict(job=inventory["job"], paths=[
                            f["path"] for f in inventory["workspace"]["recent"]])),
                        ("workspace_read", dict(job=dev["job"],
                            path=dev["workspace"]["recent"][0]["path"], offset_chars=0)),
                    ])
                return await super().respond(*args, **kwargs)

        backend = Briefing([("inspect_job_catalog", dict(job_id=None, after_job_id=None))])
        app = await self.start(backend)
        await app.request_cognition("Morning, anything I should know?", interaction=REMOTE_TEXT_DIALOGUE)
        self.assertEqual(len(backend.results), 4)
        page = backend.results[0]
        self.assertEqual(page["jobs"][2]["latest_run"], {"run": "RUN2", "status": "stopped"})
        self.assertIn("latest_finished_at", page["jobs"][2])
        self.assertNotIn("analysis-complete", json.dumps(page))
        initial, final = backend.requests[0][0], backend.requests[-1][0]
        for marker in ("revised-roadmap", "analysis-complete", "process-lessons",
                       "Inventory pilot remains on hold."):
            self.assertNotIn(marker, initial)
            self.assertIn(marker, final)
        self.assertIn("acquisitions_remaining: 1", final)
        history = json.dumps(backend.results[1])
        self.assertLess(history.index("Inventory pilot remains on hold."),
                        history.index("Inventory pilot approved."))
        self.assertIn("Inventory pilot approved.", final)

    async def test_omitted_decision_recovered_by_listing_and_read(self):
        job = self.jobs.create_job("Planning")
        for i, name in enumerate(("decision.md", "a.md", "b.md", "c.md")):
            self.ws.write(job.id, name, "create", "hold-407" if not i else "routine")
            os.utime(self.root / "work/JOB1" / name, (100 + i, 100 + i))
        backend = ScriptedBackend([
            ("inspect_job_catalog", dict(job_id=job.id, after_job_id=None)),
            ("workspace_list", dict(job="JOB1", directory="", cursor=None)),
            ("workspace_read", dict(job="JOB1", path="decision.md", offset_chars=0)),
        ])
        app = await self.start(backend)
        await app.request_cognition("Check outstanding decisions")
        hint = backend.results[0]["jobs"][0]["workspace"]
        self.assertEqual(hint["omitted_files"], 1)
        self.assertNotIn("decision.md", json.dumps(hint))
        self.assertIn("decision.md", backend.requests[2][0])
        self.assertNotIn("hold-407", backend.requests[2][0])
        self.assertIn("hold-407", backend.requests[3][0])

    async def test_displaced_finding_and_conflicting_fresh_health_are_available(self):
        job = self.jobs.create_job("Readiness")
        self.publish(job, "voice was available", JobRunStatus.COMPLETED)
        self.publish(job, "storage was available", JobRunStatus.COMPLETED)
        backend = ScriptedBackend([
            ("search_findings", dict(query="voice", limit=1)),
            ("inspect_runtime_health", {}),
        ])
        app = await self.start(backend)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        initial = backend.requests[0][0]
        self.assertIn("storage was available", initial)
        self.assertNotIn("voice was available", initial)
        self.assertEqual(backend.results[0]["findings"][0]["id"], "FIND1")
        self.assertIn("voice was available", backend.requests[2][0])
        self.assertIs(backend.results[1]["capabilities"]["voice_available"], False)
        self.assertIn(json.dumps('"voice_available": false')[1:-1], backend.requests[2][0])

    def publish(self, job, claim, status):
        run = self.jobs.create_run(job.id)
        self.jobs.transition_run(run.id, JobRunStatus.RUNNING)
        self.jobs.create_finding(job.id, run.id, "task", 1, "topic", FindingKind.OBSERVATION,
                                 claim, (FindingEvidence(1, "inspect_runtime_health", "ok",
                                                         FindingEvidenceClass.RUNTIME_INSPECTION),))
        self.jobs.transition_run(run.id, status, outcome_summary="summary-" + claim[:10])

    async def test_same_job_feedback_is_frozen_scoped_and_completion_gated(self):
        job = self.jobs.create_job("Communications")
        other = self.jobs.create_job("Other")
        self.publish(job, "receipt-unknown", JobRunStatus.COMPLETED)
        self.publish(job, "hidden-claim", JobRunStatus.STOPPED)
        self.publish(other, "private", JobRunStatus.COMPLETED)
        self.ws.write(other.id, "other.md", "create", "secret")
        self.ws.write(job.id, "baseline.md", "create", "file-body")
        backend = ScriptedBackend()
        app = await self.start(backend)
        binding = app.start_job_run(job.id)
        await app.work_job_run_once(binding.run.id)
        first = backend.requests[0][0]
        for item in ("receipt-unknown", "FIND1", "RUN2", "baseline.md", "summary-hidden-cla"):
            self.assertIn(item, first)
        for item in ("hidden-claim", "summary-private", "other.md", "file-body"):
            self.assertNotIn(item, first)
        self.ws.write(job.id, "later.md", "create", "test")
        frozen = app._job_history_sections()
        self.assertIn("baseline.md", str(frozen))
        self.assertNotIn("later.md", str(frozen))
        with patch.object(app.current_job_execution_context, "simulation_authorized", True):
            self.assertEqual(app._job_history_sections(), ())

    def test_scan_limit_and_clipping_are_explicit(self):
        job = self.jobs.create_job("Test")
        self.publish(job, "a" * 401, JobRunStatus.COMPLETED)
        self.ws.write(job.id, "0.md", "create", "data")
        for i in range(1, 101):
            (self.root / f"work/JOB1/{i}.md").touch()
        self.assertEqual(workspace_hint(self.ws, job.id), {"status": "scan_limit"})
        packet = job_handoff(self.jobs, self.ws, job.id, 2)
        self.assertIn('"truncated":true', packet)
        self.assertIn("a" * 400, packet)
        self.assertNotIn("a" * 401, packet)

    def test_hints_bounded_no_content_reads_and_fail_closed(self):
        job = self.jobs.create_job("Test")
        for i in range(5):
            self.ws.write(job.id, f"{i}.md", "create", "data")
        self.ws.write(job.id, "sub/test.md", "create", "nested")
        with patch.object(self.ws, "_read_file", side_effect=AssertionError):
            hint = workspace_hint(self.ws, job.id)
        self.assertEqual(len(hint["recent"]), 3)
        self.assertTrue(hint["nested"])
        self.assertEqual(hint["omitted_files"], 2)
        (self.root / "work/JOB1/link").symlink_to("0.md")
        self.assertEqual(workspace_hint(self.ws, job.id), {"status": "unavailable"})
        with patch.object(self.jobs, "latest_completed_finding", side_effect=OSError("secret")):
            packet = job_handoff(self.jobs, self.ws, job.id, 1)
        self.assertNotIn("secret", packet)
        self.assertIn("unavailable", packet)
