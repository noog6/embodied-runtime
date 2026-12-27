"""Exercise the offline inventory handoff against real Job and workspace state."""

from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.software_handoff import (
    Grant, Handoff, RecordedFactory, RUN42, STAND_IN, digest, encode,
)
from tests.test_workspace_cognition import Platform, ScriptedBackend


class InventoryHandoff(unittest.IsolatedAsyncioTestCase):
    source = STAND_IN

    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        await self.boot("jobs.db")
        for i in range(1, 9):
            self.app.jobs.create_job(f"fixture-{i}")
        self.app.job_workspaces.write(8, "inventory.py", "create", self.source.decode())
        self.owner = self.app.start_job_run(8)
        self.grant = Grant(self.owner.run.id, str(self.owner.task.id), digest(self.source))
        self.connect()

    async def boot(self, filename):
        self.app = RobotApplication(
            RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True),
            cognition_backend=ScriptedBackend(), platform_provider=Platform(),
            job_store=SQLiteJobStore(self.root / filename),
            job_workspace_store=FilesystemJobWorkspaceStore(self.root / "workspaces"))
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)

    def connect(self, *, restart=False):
        def open_db(name):
            return self.enterContext(closing(sqlite3.connect(self.root / name)))
        if restart:
            self.factory = RecordedFactory.reopen(open_db("factory.db"))
            self.link = Handoff.reopen(self.app, open_db("requests.db"), self.factory)
            return
        self.factory = RecordedFactory(open_db("factory.db"), self.grant)
        self.link = Handoff(self.app, open_db("requests.db"), self.factory, self.grant)

    def count(self):
        return self.factory.db.execute("SELECT count(*) FROM accepted").fetchone()[0]

    async def test_inventory_failure_reaches_owning_run_once(self):
        receipt = self.link.submit(self.grant.source)
        self.assertEqual(receipt, self.link.submit(self.grant.source))
        self.assertEqual(self.count(), 1)
        self.assertEqual(receipt["checks"], dict(self_test=0, export=0, preserved=False,
                                                 csv_header=True, reopen=2))
        self.assertEqual(receipt["origin"], "JOB8/RUN42")
        self.assertEqual(receipt["observation_source"], RUN42)
        self.assertEqual(receipt["requester"], self.owner.run.id)
        self.assertFalse(receipt["historical"])
        self.assertFalse(receipt["live_execution"])
        self.link.retain_review()
        stored = json.loads(self.app.jobs.get_run(self.owner.run.id).result_report)
        self.assertEqual(stored, receipt)
        self.assertIn("Release blocked", stored["finding"])

    def test_wrong_owner_or_occurrence(self):
        for change in (dict(profile="mira"), dict(job=7), dict(task="incorrect"), dict(run=42)):
            with self.subTest(change=change), patch.object(self.link, "grant",
                                                          replace(self.grant, **change)):
                with self.assertRaises(PermissionError):
                    self.link.submit(self.grant.source)
        with self.assertRaises(LookupError):
            self.link.inspect()
        self.assertEqual(self.count(), 0)

    def test_stale_or_truncated_input(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            self.link.submit("0"*64)
        ws = self.app.job_workspaces
        with patch.object(ws, "read", return_value=ws.read(8, "inventory.py", max_chars=2)):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                self.link.submit(self.grant.source)
        ws.write(8, "inventory.py", "append", "# edit")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.link.submit(self.grant.source)
        self.assertEqual(self.count(), 0)

    def test_changed_after_acceptance_preserves_original(self):
        self.link.submit(self.grant.source)
        self.app.job_workspaces.write(8, "inventory.py", "append", "# edit")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.link.inspect()
        self.assertEqual(self.factory.db.execute("SELECT snapshot FROM accepted").fetchone()[0],
                         self.source)

    def test_edit_during_handoff_blocks_delivery(self):
        lookup = self.factory.lookup

        def edit(attempt):
            self.app.job_workspaces.write(8, "inventory.py", "append", "# changed")
            return lookup(attempt)

        with patch.object(self.factory, "lookup", edit):
            with self.assertRaisesRegex(ValueError, "stale"):
                self.link.submit(self.grant.source)
        self.assertEqual(self.count(), 1)
        self.assertIsNone(self.app.jobs.get_run(self.owner.run.id).result_report)

    def test_retry_after_lost_ack_uses_same_attempt(self):
        submit = self.factory.submit

        def lose_ack(*args):
            submit(*args)
            raise TimeoutError

        with patch.object(self.factory, "submit", side_effect=lose_ack) as send:
            with self.assertRaises(TimeoutError):
                self.link.submit(self.grant.source)
            receipt = self.link.submit(self.grant.source)
            send.assert_called_once()
        self.assertEqual(receipt["attempt"], send.call_args.args[0])
        self.assertEqual(self.count(), 1)

    def test_no_ack_before_acceptance_cannot_relaunch(self):
        with patch.object(self.factory, "submit", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.link.submit(self.grant.source)
        with self.assertRaisesRegex(LookupError, "unresolved"):
            self.link.submit(self.grant.source)
        self.assertEqual(self.count(), 0)

    def test_mismatched_or_forged_evidence(self):
        lookup = self.factory.lookup
        for change in (dict(request="unrelated"), dict(attempt="other"), dict(cleanup=False),
                       dict(checks={"self_test": 0}), dict(verdict="approved")):
            def forged(attempt):
                return encode({**json.loads(lookup(attempt)), **change})
            with self.subTest(change=change), patch.object(self.factory, "lookup", forged):
                with self.assertRaisesRegex(ValueError, "unverified"):
                    self.link.submit(self.grant.source)
            self.assertIsNone(self.link.db.execute("SELECT receipt FROM requests").fetchone()[0])
        self.assertEqual(self.count(), 1)

    def test_corrupt_cached_receipt_is_rejected(self):
        self.link.submit(self.grant.source)
        with self.link.db:
            self.link.db.execute("UPDATE requests SET receipt='{}'")
        with self.assertRaisesRegex(ValueError, "unverified"):
            self.link.inspect()
        self.assertEqual(self.count(), 1)

    def test_mismatched_factory_request(self):
        for key in ("suite", "image", "probe", "order", "origin"):
            grant = replace(self.grant, **{key: "wrong"})
            with self.subTest(key=key), patch.object(self.factory, "grant", grant):
                with self.assertRaisesRegex(ValueError, "factory refused"):
                    self.factory.submit("attempt", encode(vars(self.grant)), self.source)
        self.assertEqual(self.count(), 0)

    def test_stop_during_lookup(self):
        lookup = self.factory.lookup

        def stopped(attempt):
            self.app.finish_job_run(JobRunStatus.STOPPED)
            return lookup(attempt)

        with patch.object(self.factory, "lookup", stopped):
            with self.assertRaisesRegex(RuntimeError, "stale_job_work_binding"):
                self.link.submit(self.grant.source)
        self.assertIsNone(self.app.jobs.get_run(self.owner.run.id).result_report)

    async def test_lost_ack_restart_and_later_owner(self):
        submit = self.factory.submit

        def lose_ack(*args):
            submit(*args)
            raise TimeoutError

        with patch.object(self.factory, "submit", lose_ack):
            with self.assertRaises(TimeoutError):
                self.link.submit(self.grant.source)
        # Capture the durable running state before orderly teardown changes it.
        with closing(sqlite3.connect(self.root / "jobs.db")) as db, \
                closing(sqlite3.connect(self.root / "restart.db")) as copy:
            db.backup(copy)
        self.link.db.close()
        self.factory.db.close()
        await self.app.stop()
        await self.boot("restart.db")
        self.connect(restart=True)
        self.app.start_job_run(7)
        with self.assertRaises(PermissionError):
            self.link.inspect()
        self.app.finish_job_run(JobRunStatus.STOPPED)
        self.app.start_job_run(8)
        with self.assertRaises(PermissionError):
            self.link.submit(self.grant.source)
        recovered = self.link.inspect()
        self.assertTrue(recovered["historical"])
        self.assertEqual(recovered["requester"], self.owner.run.id)
        self.assertEqual(self.link.inspect(), recovered)
        self.assertEqual(self.count(), 1)
        with self.assertRaisesRegex(PermissionError, "historical"):
            self.link.retain_review()
        old = self.app.jobs.get_run(self.owner.run.id)
        self.assertEqual(old.status, JobRunStatus.INTERRUPTED)
        self.assertIsNone(old.result_report)
