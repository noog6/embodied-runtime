"""Job routing plus an optional paired recovery drill with synthetic evidence."""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore
from embodied_runtime.jobs import inventory_admission as a, inventory_delivery as d
from embodied_runtime.jobs.model import JobTarget
from embodied_runtime.profile import RobotProfile
from tests.test_inventory_admission import _trust_fixture, _worker
from tests.test_workspace_cognition import Platform, ScriptedBackend


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.enterContext(patch.object(a, "CONTROL", self.root))
        self.enterContext(patch.object(d, "STATE", self.state))
        self.backend = ScriptedBackend()
        self.backend.respond = AsyncMock(side_effect=AssertionError("unexpected provider"))
        await self.boot()
        for i in range(8):
            self.app.jobs.create_job(f"job-{i}", target=JobTarget("agent", "cog"))
        for _ in range(45):
            run = self.app.jobs.create_run(8)
            self.app.jobs.transition_run(run.id, JobRunStatus.RUNNING)
            self.app.jobs.transition_run(run.id, JobRunStatus.COMPLETED)
        self.app.job_workspaces.write(8, "inventory.py", "create", "inert")
        self.current = self.app.start_job_run(8)
        self.task = str(self.current.task.id)
        self.path = self.root / ("revision-" + self.task + ".json")
        self.path.touch()

    async def boot(self):
        self.app = RobotApplication(
            RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True), cognition_backend=self.backend,
            platform_provider=Platform(), job_store=SQLiteJobStore(self.root / "jobs.db"),
            job_workspace_store=FilesystemJobWorkspaceStore(self.root / "workspaces"))
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)

    async def work(self):
        await self.app.work_job_run_once(self.current.run.id)
        self.backend.respond.assert_not_awaited()
        return self.app.jobs.get_run(self.current.run.id)

    async def test_current_pass(self):
        receipt = dict(owner=dict(run=46, task=self.task), request="b"*64, submission="c"*64,
                       verdict="pass", wall_s=1.2, evidence=dict(source="a"*64, self_test=0,
                                                             lifecycle=True, export_checks="pass"))
        with patch.object(a, "submit", return_value=dict(receipt=receipt, defects=[])) as submit:
            result = await self.work()
            submit.assert_awaited_once()
            self.assertEqual(result.status, JobRunStatus.COMPLETED)
            self.assertIn("No release authorized", result.result_report)
            self.assertIn("At submission", result.outcome_summary)

    async def test_conflicting_grants(self):
        (self.root / ("history-" + self.task + ".json")).touch()
        with patch.object(a, "submit") as submit:
            self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
            submit.assert_not_called()

    async def test_invalid_grant_does_not_fall_back(self):
        self.assertEqual((await self.work()).status, JobRunStatus.FAILED)

    async def test_history_conflict_and_interruption(self):
        grant = dict(slot=1, owner=dict(run=46, task=self.task), source="e"*64, bundle="f"*64)
        frame = b"stand-in"
        submission = sha256(frame).hexdigest()
        token = sha256(d.canonical(grant)).hexdigest()
        a.reserve(self.state, grant, frame)
        read = dict(slot=1, owner=grant["owner"], source=grant["source"], submission=submission,
                    admission=token, reader=dict(run=47, task=str(UUID(int=47))), priorities={})
        raw = d.canonical(dict(status="interrupted", cleanup=True, request="d"*64,
                               verdict="unverified")) + b"\n"
        read["evidence"] = sha256(raw).hexdigest()
        with self.assertRaises(ValueError):
            d._recover(read, raw)
        a.acknowledge(self.state, grant, submission, (token+submission).encode()+bytes(32))
        self.assertFalse(d.report(d._recover(read, raw), read)[0])
        self.assertFalse(d.report(d._recover(read, raw), read)[0])
        with self.assertRaises(ValueError):
            d._recover(read, raw + b" ")
        with self.assertRaises(ValueError):
            a.reserve(self.state, dict(slot=2, owner=dict(run=47), bundle="f"*64), b"new")

    @unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "paired ReFactory checkout")
    async def test_lost_reply_and_new_reader(self):
        import multiprocessing
        from factories.software import admission, history
        rf = self.root / "rf"
        rf.mkdir(mode=0o700)
        self.enterContext(patch.object(admission, "ROOT", rf))
        self.enterContext(patch.object(admission, "CONTROL", self.root))
        self.enterContext(patch.object(a.software, "authenticate"))
        self.enterContext(patch.object(Path, "lstat", _trust_fixture(self.root)))
        grant = admission.preview(46, self.task, sha256(b"inert").hexdigest(), 1, int(time.time())+600)
        self.path.write_bytes(d.canonical(grant))
        client, server = socket.socketpair()
        proc = multiprocessing.get_context("spawn").Process(
            target=_worker, args=(self.root, server, self.task, 1))
        proc.start()
        server.close()

        async def connect(path, **kwargs):
            return await asyncio.open_connection(sock=client, **kwargs)

        self.enterContext(patch.object(asyncio, "open_unix_connection", connect))
        try:
            # Fail after worker completion but before local durable settlement.
            with patch.object(a, "settle", side_effect=ConnectionError):
                self.assertEqual((await self.work()).status, JobRunStatus.FAILED)
        finally:
            proc.join(5)
            if proc.is_alive():
                proc.terminate()
                proc.join()
        self.assertEqual(proc.exitcode, 0)
        await self.app.stop()
        await self.boot()
        self.assertEqual(self.app.jobs.get_run(46).status, JobRunStatus.FAILED)
        self.app.job_workspaces.write(8, "inventory.py", "upsert", "newer")
        self.enterContext(patch.object(admission, "supervise", side_effect=AssertionError))
        for priorities in ({"write_failure": "P3"}, {}):
            self.current = self.app.start_job_run(8)
            task = str(self.current.task.id)
            permission = history.preview(1, self.current.run.id, task, int(time.time())+600, priorities)
            (self.root / ("history-" + task + ".json")).write_bytes(d.canonical(permission))
            client, server = socket.socketpair()
            peer = Mock(wraps=server)
            peer.getsockopt.return_value = struct.pack("3i", 1, os.geteuid()+1, 1)
            handle = asyncio.create_task(asyncio.to_thread(history.handle, peer, task, os.geteuid()+1))
            with server:
                result = await asyncio.wait_for(self.work(), timeout=5)
                await handle
            self.assertEqual(result.status, JobRunStatus.COMPLETED, result)
            self.assertIn("Historical JOB8/RUN46", result.result_report)
            self.assertIn("P3 (owner) S2 write_failure", result.result_report)
            self.assertIn("Release blocked", result.result_report)
            self.assertIn("First P3 S2 write_failure", result.outcome_summary)
            self.assertIn(grant["source"], result.result_report)
        with a.transaction(self.state) as db:
            self.assertEqual(db.execute("SELECT verdict FROM attempts").fetchall(), [("fail",)])
        self.assertEqual(len(list(rf.glob("*.claim"))), 1)
        self.assertEqual(self.app.jobs.get_run(46).status, JobRunStatus.FAILED)
