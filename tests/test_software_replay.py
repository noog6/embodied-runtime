"""Stage 3B live path with a scripted decision and an inert transport."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import sqlite3
import sys
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore, software
from embodied_runtime.jobs.model import JobTarget
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


@unittest.skipUnless(sys.platform == "linux", "Linux-only grant")
class Replay(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(software, "CONTROL", self.root))
        self.enterContext(patch.object(software, "SOURCE", sha256(b"inert").hexdigest()))
        self.backend = ScriptedBackend()
        self.backend.respond = AsyncMock(side_effect=[
            '{"submit":"inventory-baseline-v1"}', '{"report":"Export destroyed the database."}'])
        self.app = RobotApplication(
            RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True), cognition_backend=self.backend,
            platform_provider=Platform(), job_store=SQLiteJobStore(self.root / "jobs.db"),
            job_workspace_store=FilesystemJobWorkspaceStore(self.root / "workspaces"))
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)
        for i in range(8):
            self.app.jobs.create_job(f"job-{i}", target=JobTarget("agent", "cog"))
        for _ in range(42):
            run = self.app.jobs.create_run(8)
            self.app.jobs.transition_run(run.id, JobRunStatus.RUNNING)
            self.app.jobs.transition_run(run.id, JobRunStatus.COMPLETED)
        self.app.job_workspaces.write(8, "inventory.py", "create", "inert")
        self.current = self.app.start_job_run(8)
        self.owner = dict(run=self.current.run.id, task=str(self.current.task.id))
        self.grant = dict(action="submit", owner=self.owner, reader=self.owner)
        (self.root / (self.owner["task"] + ".json")).touch()
        self.admission = sha256(software.canonical(self.grant)).hexdigest()
        self.load = self.enterContext(patch.object(software, "load", return_value=self.grant))
        self.link = self.enterContext(patch.object(software, "exchange", side_effect=self.reply))

    async def reply(self, grant, check):
        check()
        result = dict(owner=self.owner, admission=self.admission, attempt="job8-" + UUID(self.owner["task"]).hex,
                      request="a"*64, source=software.SOURCE, suite=software.PROBE,
                      image=software.IMAGE, worker=software.WORKER, cleanup=True,
                      status="defect_reproduced", checks=software.CHECKS, wall_s=1,
                      reported_child_cpu_s=0.2)
        token = sha256(software.canonical(grant)).hexdigest()
        return software.canonical(dict(grant=token, result=result)) + b"\n"

    async def work(self):
        await self.app.work_job_run_once(self.current.run.id)
        return self.app.jobs.get_run(self.current.run.id)

    async def test_manual_review(self):
        run = await self.work()
        self.assertEqual(run.status, JobRunStatus.COMPLETED, run)
        self.assertIn("Release blocked", run.result_report)
        self.assertIn('"preserved":false', run.result_report)
        self.assertEqual(self.link.await_count, 1)
        self.assertTrue(all(call.kwargs["tools"] == () for call in self.backend.respond.await_args_list))

    async def test_lost_ack_lookup(self):
        self.link.side_effect = ConnectionError()
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        self.current = self.app.start_job_run(8)
        task = str(self.current.task.id)
        (self.root / (task + ".json")).touch()
        self.grant.update(action="inspect", reader=dict(task=task, run=self.current.run.id))
        self.link.side_effect = self.reply
        self.assertIn('"historical":true', (await self.work()).result_report)
        self.assertEqual(self.backend.respond.await_count, 2)

    async def test_decline(self):
        self.backend.respond.side_effect = ['{"decline":"no"}']
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        self.link.assert_not_called()

    async def test_changed_source(self):
        self.app.job_workspaces.write(8, "inventory.py", "upsert", "changed")
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        self.link.assert_not_called()

    async def test_strict_receipt(self):
        raw = await self.reply(self.grant, lambda: None)
        for field, wrong in (("admission", "other"), ("cleanup", False), ("checks", {}), ("extra", "instructions"),
                             ("source", "b"*64), ("owner", {}), ("wall_s", True)):
            packet = json.loads(raw)
            packet["result"][field] = wrong
            with self.assertRaises(ValueError):
                software.verified(software.canonical(packet) + b"\n", self.grant, self.admission)

    async def test_no_marker_and_wrong_context(self):
        context = self.app._context_for_run(self.current.run.id)
        self.assertFalse(software.selected("mira", context, "manual"))
        self.assertFalse(software.selected("cog", context, "heartbeat"))
        (self.root / (self.owner["task"] + ".json")).unlink()
        self.assertFalse(software.selected("cog", context, "manual"))

    async def test_reopen_and_concurrent_reservation(self):
        db = self.app.jobs
        db.reserve_inventory_replay("attempt", "owner", grant="allocation")
        reopened = SQLiteJobStore(self.root / "jobs.db")
        self.addCleanup(reopened.close)
        for key in ("attempt", "new"):
            with self.assertRaises(sqlite3.IntegrityError):
                reopened.reserve_inventory_replay(key, "new-owner", grant="allocation")
        with self.assertRaises(ValueError):
            reopened.reserve_inventory_replay("attempt", "wrong", grant=None)
        reopened.reserve_inventory_replay("attempt", "owner", grant=None)
        reopened.record_inventory_receipt("attempt", "owner", "a")
        db.record_inventory_receipt("attempt", "owner", "a")
        with self.assertRaises(ValueError):
            db.record_inventory_receipt("attempt", "owner", "b")

    async def test_stale_after_admission(self):
        async def stale(grant, check):
            packet = await self.reply(grant, check)
            self.app.job_workspaces.write(8, "inventory.py", "upsert", "changed")
            return packet

        self.link.side_effect = stale
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        self.assertEqual(self.backend.respond.await_count, 1)

    async def test_invalid_choice_cannot_submit(self):
        self.backend.respond.side_effect = ['{"submit":"anything-else"}']
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        self.link.assert_not_called()
