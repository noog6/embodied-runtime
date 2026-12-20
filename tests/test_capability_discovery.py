"""Read-only discovery across operator stages, launches and Job boundaries."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime import capabilities
from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cli import parse_launch_arguments
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import SQLiteJobStore
from embodied_runtime.jobs.catalog import inspect_catalog
from embodied_runtime.jobs.procedure import ProcedureProposal
from embodied_runtime.launch_identity import LaunchIdentity, checkout_head
from embodied_runtime.memory import SQLiteMemoryStore
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile
from tests.test_job_result_retrieval import Platform, ScriptedBackend


def lookup(name):
    return ("inspect_capability_catalog", {"name": name})


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, calls, *, memory=True, jobs=True, attempts=6, identity=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        backend = ScriptedBackend(calls)
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(startup_prompt="private prompt", launch_identity=identity),
            cognition_backend=backend, platform_provider=Platform(),
            job_store=SQLiteJobStore(root / "jobs.sqlite3") if jobs else None,
            persistent_memory_store=SQLiteMemoryStore(root / "memory.sqlite3") if memory else None,
            operator_limits=OperatorLimits(operator_acquisitions=attempts))
        await app.start()
        self.addAsyncCleanup(app.stop)
        return app, backend

    async def test_second_lookup_can_expire_before_interpretation(self):
        app, backend = await self.start([
            lookup("procedures"), lookup(None), lookup(None), lookup("recall_memory"),
            ("recall_memory", {"query": "must not run"}),
        ])
        with patch.object(app, "_execute_memory_recall", side_effect=AssertionError):
            await app.request_cognition("Investigate available tools")
        self.assertIn("recall_memory", backend.results[1]["offered"])
        self.assertEqual(backend.results[1], backend.results[2])  # cached observation
        self.assertEqual(backend.results[1]["acquisitions_before_lookup"], 1)
        for prompt, tools in backend.requests[2:]:
            self.assertNotIn("recall_memory", tools)
            self.assertIn("remember", tools)
            self.assertIn("Stage limit excludes", prompt)
            self.assertIn("recall_memory", prompt.split("Stage limit excludes")[1].split(".")[0])
        detail = backend.results[3]
        self.assertTrue(detail["implemented"])
        self.assertFalse(detail["offered_here"])
        self.assertEqual(detail["restriction"], "acquisition_stage_limit")
        self.assertFalse(detail["successful_read_this_episode"])
        self.assertEqual(backend.results[4]["status"], "rejected")
        await app.request_cognition("New episode")
        self.assertIn("recall_memory", backend.requests[-1][1])

    async def test_recall_evidence_is_scoped_to_the_current_episode(self):
        app, backend = await self.start([
            ("recall_memory", {"query": "Private name"}), lookup("recall_memory"),
            lookup("persistent_memory"),
        ])
        await app.request_cognition("Check memory")
        detail = backend.results[1]
        self.assertTrue(detail["successful_read_this_episode"])
        self.assertTrue(detail["offered_here"])
        self.assertEqual(detail["request_kind"], "acquisition")
        self.assertNotIn("Private name", json.dumps(detail))
        self.assertIn("recall_memory expires after 1", backend.requests[1][0])
        self.assertNotIn("recall_memory", backend.results[2]["detail"]["offered"])
        backend.calls.append(lookup("recall_memory"))
        await app.request_cognition("Check again")
        self.assertFalse(backend.results[-1]["successful_read_this_episode"])

    async def test_unconfigured_and_unknown_are_different(self):
        app, backend = await self.start([lookup("recall_memory"), lookup("not_a_feature")],
                                        memory=False, attempts=2)
        await app.request_cognition("Inventory")
        memory, unknown = backend.results
        self.assertFalse(memory["detail"]["configured"])
        self.assertEqual(memory["restriction"], "memory_not_configured")
        self.assertEqual(unknown["status"], "not_listed")
        self.assertNotIn("implemented", unknown)
        self.assertIn("Read budget closed", backend.requests[-1][0])
        self.assertNotIn("inspect_capability_catalog", backend.requests[-1][1])
        self.assertNotIn("private prompt", json.dumps(backend.results))

    async def test_comparison_reports_only_observed_state_changes(self):
        app, backend = await self.start([lookup("inventory")])
        await app.request_cognition("Inventory")
        detail = backend.results[0]["detail"]
        self.assertIsNone(detail["features"]["procedures"]["enabled"])
        self.assertFalse(detail["features"]["initiative"]["enabled"])
        self.assertTrue(detail["features"]["persistent_memory"]["configured"])
        self.assertNotIn("private prompt", json.dumps(detail))
        self.assertLess(len(json.dumps(detail)), 8000)
        token = detail["baseline"]
        other, reader = await self.start([lookup("changes:" + token), lookup("changes:v2:0"),
                                          lookup("changes:" + token.replace("operator", "job"))],
                                         memory=False)
        await other.request_cognition("Check changes")
        self.assertEqual(reader.results[0]["detail"]["changed_to"], {
            "persistent_memory": {"configured": False, "enabled": False}})
        self.assertEqual([r["status"] for r in reader.results[1:]], ["rejected", "rejected"])

    async def test_deployment_is_launch_evidence_and_private_text_stays_private(self):
        with tempfile.TemporaryDirectory() as folder:
            doc = Path(folder) / "policy"
            doc.write_bytes(b"Private rule.\n")
            _, args, _ = parse_launch_arguments(["--charter", str(doc)])
            with patch("embodied_runtime.launch_identity.checkout_head", return_value="a" * 40):
                identity = LaunchIdentity.capture(
                    {"version": 7, "runtime_revision": "b" * 40, "package_revision": "private"},
                    args.instruction_digests)
            doc.write_text("Changed since launch")
        app, backend = await self.start([lookup("deployment")], identity=identity)
        with patch("subprocess.run", side_effect=AssertionError):
            await app.request_cognition("Which revision?")
        detail = backend.results[0]["detail"]
        self.assertEqual(detail["deployment_version"], 7)
        self.assertEqual(detail["checkout_head_at_launch"], "a" * 40)
        self.assertEqual(detail["runtime_revision_at_deploy"], "b" * 40)
        self.assertIsNone(detail["package_revision_at_deploy"])
        self.assertEqual(detail["charter_sha256"], hashlib.sha256(b"Private rule.\n").hexdigest())
        self.assertIsNone(detail["operating_principles_sha256"])
        self.assertNotIn("private", json.dumps(detail).lower())
        self.assertNotIn(folder, json.dumps(detail))

    def test_checkout_identification_rejects_unrelated_repo(self):
        import embodied_runtime.launch_identity as identity
        root = Path(identity.__file__).resolve().parents[1]
        with patch.object(Path, "exists", return_value=True), patch("subprocess.run") as git:
            git.return_value.stdout = f"{root}\n" + "a" * 40 + "\n"
            self.assertEqual(checkout_head(), "a" * 40)
            git.return_value.stdout = "/other/repo\n" + "b" * 40 + "\n"
            self.assertIsNone(checkout_head())

    def test_missing_git_is_not_a_startup_dependency(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertIsNone(checkout_head())

    async def test_no_new_tool_when_jobs_disabled(self):
        app, backend = await self.start([], jobs=False)
        await app.request_cognition("Capabilities")
        self.assertNotIn(capabilities.INSPECT_CAPABILITIES.name, backend.requests[0][1])

    async def test_procedure_summary_never_exposes_authored_text_or_marks_supply(self):
        app, _ = await self.start([])
        store = app.jobs
        job = store.create_job("Practice")
        store.set_procedure_enabled(job.id, True)
        store.seed_procedure(job.id, ProcedureProposal(*(["private steps"] * 7)))

        def inspect():
            result = inspect_catalog(store, json.dumps({"job_id": job.id, "after_job_id": None}))
            self.assertNotIn("private steps", json.dumps(result))
            return result["jobs"][0]

        self.assertEqual(inspect()["pending_procedure_version"], 1)
        self.assertIsNone(inspect()["latest_run_procedure_supplied"])
        store.review_procedure(job.id, 1, activate=True)
        run = store.create_run(job.id)
        store.capture_run_procedure(job.id, run.id)
        self.assertTrue(inspect()["procedure_enabled"])
        self.assertEqual(inspect()["active_procedure_version"], 1)
        self.assertFalse(inspect()["latest_run_procedure_supplied"])
        self.assertFalse(store.get_run_procedure(run.id)["supplied"])
        store.mark_procedure_supplied(run.id)
        self.assertTrue(inspect()["latest_run_procedure_supplied"])
