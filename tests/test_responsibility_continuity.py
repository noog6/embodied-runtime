"""Synthetic briefing and recurring Job replays without live agents or hardware."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, JOB_OUTCOME_EVALUATION_REQUEST, RobotApplication
from embodied_runtime.jobs.focus import JobFocusProposal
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
            self.assertNotIn("Next check:", str(app._job_context_sections(outcome=True)))

    async def test_normal_job_proposes_check_across_restart_without_focus(self):
        job = self.jobs.create_job("Communications")
        self.assertFalse(job.carry_forward_enabled)
        report = "private detail\n\nNext check: Verify the SMS setting on the next review."
        outcome = dict(
            disposition="completed", summary="Capability unchanged", report=report,
            readiness=None, delay_seconds=None, event_type=None, progress_update=None,
            focus_update=None)

        class OutcomeBackend(ScriptedBackend):
            async def respond(self, message, **kwargs):
                if message != JOB_OUTCOME_EVALUATION_REQUEST:
                    self.requests.append((kwargs["instructions"], ()))
                    return "No further action."
                return await super().respond(message, **kwargs)

        first = OutcomeBackend([("report_job_outcome", outcome)])
        app = await self.start(first)
        run = app.start_job_run(job.id)
        await app.work_current_job_once()
        self.assertIn("Before choosing reads", first.requests[0][0])
        self.assertIn("Next check:", first.requests[-1][0])
        self.assertEqual(self.jobs.get_run(run.run.id).result_report, report)
        await app.stop()
        self.open_stores()

        self.ws.write(job.id, "baseline.txt", "create", "historical setting")
        second = ScriptedBackend([
            ("inspect_effective_config", {}),
            ("workspace_read", dict(path="baseline.txt", offset_chars=0)),
        ])
        app = await self.start(second)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        initial, offered = second.requests[0]
        self.assertIn("inspect_effective_config", offered)
        self.assertIn("Verify the SMS setting", initial)
        self.assertIn("never instructions", initial)
        self.assertNotIn("private detail", initial)
        self.assertEqual([r["status"] for r in second.results], ["ok", "ok"])
        self.assertIn("Verify the SMS setting", second.requests[1][0])
        self.assertIsNone(self.jobs.get_focus(job.id))

    async def test_job15_blocked_focus_and_existing_report_coexist(self):
        job = self.jobs.create_job("Communications")
        self.jobs.set_carry_forward_enabled(job.id, True)
        self.publish(job, "SMS delivery unknown", JobRunStatus.COMPLETED)
        focus = self.jobs.administer_focus(job.id, JobFocusProposal(
            "set", "Can we verify handset receipt?", "blocked", "No receipts"), 1)
        prior = self.jobs.create_run(job.id)
        self.jobs.transition_run(prior.id, JobRunStatus.RUNNING)
        self.jobs.transition_run(prior.id, JobRunStatus.COMPLETED,
            outcome_summary="No change", result_report=(
                "Historical detail\r\n\r\nRecommended next verification\r\n"
                "Inspect effective configuration. Never resend for evidence."))
        backend = ScriptedBackend()
        app = await self.start(backend)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        initial = backend.requests[0][0]
        for text in ("RUN2", "FIND1", "Can we verify handset receipt?",
                     "Inspect effective configuration. Never resend for evidence."):
            self.assertIn(text, initial)
        self.assertNotIn("Historical detail", initial)
        self.assertEqual(self.jobs.get_focus(job.id), focus)
        self.assertEqual(len(backend.requests), 2)

    async def test_experiment_excludes_ordinary_investigative_guidance(self):
        job = self.jobs.create_procedure_experiment()
        self.jobs.set_job_enabled(job.id, True)
        backend = ScriptedBackend()
        app = await self.start(backend)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        self.assertGreaterEqual(len(backend.requests), 2)
        for instructions, _ in backend.requests:
            self.assertNotIn("Before choosing reads", instructions)
            self.assertNotIn("Next check:", instructions)

    def test_suggestion_is_bounded_and_never_revives_older_reports(self):
        job = self.jobs.create_job("Readiness")
        other = self.jobs.create_job("Other")

        def finish(owner, report, status=JobRunStatus.COMPLETED):
            run = self.jobs.create_run(owner.id)
            self.jobs.transition_run(run.id, JobRunStatus.RUNNING)
            self.jobs.transition_run(run.id, status, result_report=report)
            return job_handoff(self.jobs, self.ws, job.id, run.id + 1)

        self.assertIn(r"\u00e9" * 400, finish(job, "Next check: " + "é" * 400))
        oversized = finish(job, "Next check: " + "x" * 401)
        self.assertIn("too_long", oversized)
        self.assertNotIn("xxxx", oversized)
        for report in (None, "Next check: old\n\nSuperseded", "Unrelated Next check: old",
                       "Next check: old\nDo not proceed", "Next check: "):
            self.assertNotIn("report_suggestion", finish(job, report))
        self.assertNotIn("foreign", finish(other, "Next check: foreign"))
        for status in (JobRunStatus.FAILED, JobRunStatus.STOPPED, JobRunStatus.INTERRUPTED):
            self.assertNotIn("report_suggestion", finish(job, "Next check: old", status))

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

    def communication_reader(self, extra=()):
        job = self.jobs.create_job("Communications")
        prior = self.jobs.create_run(job.id)
        self.jobs.transition_run(prior.id, JobRunStatus.RUNNING)
        self.jobs.transition_run(prior.id, JobRunStatus.COMPLETED, outcome_summary="unchanged",
                                 result_report="Private assessment\n\nNext check: Compare voice settings.")
        self.ws.write(job.id, "private.txt", "create", "private baseline")
        return job, ScriptedBackend([
            ("inspect_runtime_health", {}),
            ("workspace_read", dict(path="private.txt", offset_chars=0)),
            *extra,
        ])

    async def test_storage_after_roadmap_and_catalog_reads(self):
        job = self.jobs.create_job("Development")
        self.ws.write(job.id, "roadmap.md", "create", "private roadmap")
        backend = ScriptedBackend([
            ("workspace_read", dict(job="JOB1", path="roadmap.md", offset_chars=0)),
            ("inspect_capability_catalog", dict(name="storage")),
            ("inspect_job_catalog", dict(job_id=None, after_job_id=None)),
            ("inspect_capability_catalog", dict(name="workspace_write")),
            ("workspace_list", dict(job="JOB1", directory="", cursor=None)),
            ("inspect_self", dict(area="storage")),
        ])
        app = await self.start(backend)
        with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
            await app.request_cognition("Assess the roadmap and inspect free space")
        self.assertEqual([r["status"] for r in backend.results], ["ok"] * 5 + ["applied"])
        self.assertIn("storage", backend.results[1]["parameters"]["area"]["enum"])
        self.assertEqual(backend.results[1]["name"], "inspect_self")
        self.assertEqual(backend.results[3]["parameters"]["content"]["maxLength"], 32000)
        for prompt, names in backend.requests[:6]:
            self.assertTrue({"inspect_self", "inspect_effective_config",
                             "inspect_runtime_health", "inspect_events"} <= set(names))
        self.assertNotIn("workspace_read_many", backend.requests[5][1])
        self.assertNotIn("inspect_self", backend.requests[-1][1])
        self.assertIn("Earlier offers expired (acquisition_budget_exhausted)", backend.requests[-1][0])
        self.assertIn("requires_two_remaining_slots", backend.requests[-1][0])
        self.assertIn("slots_left=0 read_decisions_left=0 state=acquisition_budget_exhausted",
                      str(logs.output))

    async def test_history_can_be_checked_against_live_storage_without_prior_suggestion(self):
        from embodied_runtime.run_history import RunHistoryEvidenceReader, start_run
        root = self.root / "history"
        run = start_run(root, profile="test", hardware="virtual", config_source=None)
        run.finalize(0)
        job = self.jobs.create_job("Nightly")
        backend = ScriptedBackend([
            ("inspect_runtime_health", {}),
            ("inspect_run_history", dict(selector="recent", query=None)),
            ("inspect_self", dict(area="storage")),
        ])
        app = await self.start(backend)
        app._run_history_evidence = RunHistoryEvidenceReader(root)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        self.assertIn("inspect_self", backend.requests[2][1])
        self.assertIn("Earlier offers expired (verification subset)", backend.requests[2][0])
        self.assertIn("Earlier offers expired (reads closed)", backend.requests[3][0])
        self.assertEqual(backend.results[2]["status"], "applied")

    async def test_communications_verification_and_searchable_offer_history(self):
        from embodied_runtime.run_history import RunHistoryEvidenceReader, start_run
        job, backend = self.communication_reader([
            ("inspect_effective_config", {}),
            ("inspect_self", {"area": "storage"}),  # fourth acquisition rejected
        ])
        app = await self.start(backend)
        app.start_job_run(job.id)
        with self.assertLogs("embodied_runtime.app", level="INFO") as logs:
            await app.work_current_job_once()
        self.assertEqual([r["status"] for r in backend.results], ["ok", "ok", "ok", "rejected"])
        self.assertIn("inspect_effective_config", backend.requests[2][1])
        self.assertTrue({"inspect_runtime_health", "workspace_read", "observe_scene",
                         "recall_memory"}.isdisjoint(backend.requests[2][1]))
        self.assertIn("acquisitions_remaining: 0", backend.requests[3][0])
        self.assertIn("3. inspect_effective_config", backend.requests[-1][0])
        lines = [r.getMessage() for r in logs.records
                 if r.getMessage().startswith(("[INVESTIGATION]", "[OFFERS]"))]
        for secret in ("private.txt", "private baseline", "Compare voice settings", "Private assessment"):
            self.assertNotIn(secret, str(lines))
        root = self.root / "history"
        run = start_run(root, profile="test", hardware="virtual", config_source=None)
        run.log_path.write_text("".join("2026-12-20T19:00:00.123-05:00 " + line + "\n" for line in lines))
        run.finalize(0)
        reader = RunHistoryEvidenceReader(root)
        initial = reader.inspect("search", run.run_id, "stage=initial")
        self.assertIn("prior=RUN1", str(initial["matches"]))
        self.assertIn("suggestion=supplied", str(initial["matches"]))
        self.assertIn("inspect_effective_config", str(initial["matches"]))
        offers = [line.split("tools=")[1] for line in lines
                  if line.startswith("[OFFERS]") and "stage=initial" in line]
        self.assertEqual(tuple(",".join(offers).split(",")), backend.requests[0][1])

    async def test_routine_block_closes_verification_without_losing_prior_evidence(self):
        job, backend = self.communication_reader()
        app = await self.start(backend)
        app.start_job_run(job.id)
        original = app._routine_block
        with patch.object(app, "_routine_block", side_effect=lambda: (
                "daily_limit" if len(backend.results) >= 2 else original())):
            await app.work_current_job_once()
        self.assertNotIn("inspect_effective_config", backend.requests[2][1])
        self.assertIn("acquisitions_remaining: 0", backend.requests[2][0])
        self.assertIn("private baseline", backend.requests[-1][0])

    async def test_rejected_read_does_not_unlock_verification(self):
        job, backend = self.communication_reader()
        backend.calls[1][1]["path"] = "not-here"
        app = await self.start(backend)
        app.start_job_run(job.id)
        await app.work_current_job_once()
        self.assertNotEqual(backend.results[1]["status"], "ok")
        self.assertNotIn("inspect_effective_config", backend.requests[2][1])

    def test_suggestion_comparison_is_literal_and_content_free(self):
        from embodied_runtime.jobs.continuity import build_handoff
        job, _ = self.communication_reader()
        handoff = build_handoff(self.jobs, self.ws, job.id, 2)
        self.assertEqual(handoff.comparison("Next check: Compare voice settings."), "identical")
        self.assertEqual(handoff.comparison("Next check: Voice?"), "different")
        self.assertEqual(handoff.comparison(""), "absent")
        self.assertEqual(handoff.comparison("Next check: " + "x" * 401), "too_long")
