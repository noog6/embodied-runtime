"""Capability discovery must never grant authority or consume a worker attempt."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime import capabilities, simulation
from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend

LOOKUP = capabilities.INSPECT_CAPABILITIES.name


PLAN = dict(intent="explore", hypothesis="Baseline stays upright",
            success_criterion="No baseline fall", rationale="Fixed comparison seed")


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, calls):
        root = Path(self.enterContext(TemporaryDirectory()))
        backend = ScriptedBackend(calls)
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True),
            platform_provider=Platform(), cognition_backend=backend,
            job_store=SQLiteJobStore(root / "jobs.sqlite3"),
            job_workspace_store=FilesystemJobWorkspaceStore(root / "workspaces"))
        await app.start()
        self.addAsyncCleanup(app.stop)
        return app, backend

    async def test_operator_discovery_without_job_or_worker(self):
        app, backend = await self.start([(LOOKUP, {"name": None}), (LOOKUP, {"name": "simulate_gait"})])
        with patch.object(simulation, "benchmark") as worker, \
                patch.dict(os.environ, EMBODIED_SIMULATION_START_MIB="142"):
            await app.request_cognition("Would a new seed vary friction in replay?")
            worker.assert_not_called()
        overview, detail = backend.results
        self.assertEqual(overview["offered"], sorted(backend.requests[0][1]))
        self.assertIn("simulate_gait", overview["conditional"])
        self.assertFalse(detail["offered_here"])
        self.assertEqual(detail["scope"], "operator")
        self.assertNotIn(LOOKUP, backend.requests[-1][1])
        self.assertTrue(all("simulate_gait" not in tools for _, tools in backend.requests))
        self.assertFalse(app.jobs.list_jobs())
        protocol = detail["contract"]
        self.assertEqual(protocol["limits"]["start_mib"], 142)
        self.assertEqual(protocol["campaign"]["state"], "none")
        self.assertEqual(protocol["offered_strategies"], [])
        self.assertIsNone(protocol["offered_protocol"])
        self.assertEqual(protocol["supported_strategies"], ["explore", "refine", "validate", "compare"])
        self.assertEqual(protocol["adaptive"]["checks"], [0.7, 0.95, 1.2])
        self.assertIn("validate", backend.requests[-1][0])
        self.assertEqual(protocol["parameters"], simulation.TOOL.parameters["properties"])
        self.assertFalse(protocol["replay"]["seed_used"])
        self.assertEqual(protocol["search"]["training_friction"], [0.8, 1.1])
        self.assertEqual(protocol["evaluation"]["fixed_friction"], 0.95)
        self.assertIn("seed_used", backend.requests[-1][0])

    async def test_job_lookup_before_effect_in_either_read_slot(self):
        for first in (True, False):
            reads = [(LOOKUP, {"name": "simulate_gait"}),
                     ("workspace_list", {"directory": "", "cursor": None})]
            app, backend = await self.start((reads if first else reads[::-1]) +
                                           [("simulate_gait", {**PLAN, "seed": 1412, "candidates": 4})])
            binding = app.start_simulation()
            with patch.object(simulation, "benchmark", return_value={"simulation_only": True}) as worker:
                await app.work_job_run_once(binding.run.id)
                worker.assert_awaited_once_with(candidates=4, seed=1412, limits=simulation.Limits.load())
            detail = backend.results[0 if first else 1]
            self.assertTrue(detail["offered_here"])
            self.assertEqual(detail["scope"], "job")
            self.assertEqual(detail["contract"]["offered_protocol"], "standard")
            self.assertEqual(detail["contract"]["offered_strategies"], ["explore"])
            self.assertNotIn("strategy", detail["required"])
            self.assertEqual(backend.results[2]["status"], "applied")
            self.assertNotIn(LOOKUP, backend.requests[2][1])

    async def test_ordinary_job_and_unknown_tools(self):
        app, backend = await self.start([(LOOKUP, {"name": "simulate_gait"})])
        binding = app.start_job_run(app.jobs.create_job("Review capabilities").id)
        await app.work_job_run_once(binding.run.id)
        self.assertFalse(backend.results[0]["offered_here"])
        for args in ({}, {"name": ""}, {"name": True}, {"name": "a"*81}, {"name": None, "job": 1}):
            result = await app._execute_cognition_tool(CognitionToolCall(LOOKUP, json.dumps(args)))
            self.assertEqual(json.loads(result.output)["status"], "rejected")
        for name, status in (("inspect_self", "ok"), ("run_shell", "not_listed")):
            result = await app._execute_cognition_tool(CognitionToolCall(LOOKUP, json.dumps({"name": name})))
            self.assertEqual(json.loads(result.output)["status"], status)

    async def test_unavailable_campaign_keeps_discovery_read_only(self):
        app, backend = await self.start([(LOOKUP, {"name": "simulate_gait"})])
        with patch.object(app.jobs, "get_campaign", side_effect=RuntimeError("private detail")):
            await app.request_cognition("What checks are supported?")
        detail = backend.results[0]
        self.assertFalse(detail["offered_here"])
        self.assertEqual(detail["contract"]["campaign"], {"state": "unavailable"})
        self.assertNotIn("private detail", json.dumps(detail))
        self.assertIn("validate", detail["contract"]["supported_strategies"])

    def test_absent_engine_and_bad_budgets_do_not_imply_readiness(self):
        from importlib.metadata import PackageNotFoundError
        with patch("importlib.metadata.version", side_effect=PackageNotFoundError), \
                patch.dict(os.environ, EMBODIED_SIMULATION_CPU_S="secret-invalid-value"):
            detail = simulation.contract()
        self.assertIsNone(detail["installed_core_metadata"])
        self.assertFalse(detail["limits_valid"])
        self.assertNotIn("secret-invalid-value", json.dumps(detail))

    def test_protocol_matches_worker_without_installing_engine(self):
        gait = simulation.gait
        def run(count, seed):
            seen = []
            def measure(engine, friction, params):
                seen.append((friction, params))
                return dict(score=0, elapsed_s=31, fallen=False)
            with patch.object(gait, "padded_model", side_effect=lambda engine, mu: mu), \
                    patch.object(gait, "rollout", side_effect=measure):
                gait.experiment(gait, count, seed)
            return seen
        with patch.object(gait, "__version__", "test", create=True):
            self.assertEqual(run(0, 1412), run(0, 42))
            one, two = run(4, 1412), run(4, 42)
            self.assertNotEqual(one, two)
            self.assertEqual([mu for mu, _ in one], [0.95]*2 + [0.8, 1.1]*6 + [0.95])
            self.assertEqual([mu for mu, _ in one], [mu for mu, _ in two])
