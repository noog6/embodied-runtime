"""Calendar migration, atomic claims and text operations with virtual agents."""
from datetime import UTC, datetime
from pathlib import Path
import tempfile
import unittest

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobSchedule, SQLiteJobStore
from embodied_runtime.jobs.workspace import WorkspaceConflictError
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


class Calendars(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "jobs.db"
        self.db = SQLiteJobStore(self.path)
        self.addCleanup(self.db.close)
        self.db.create_job("Review")

    def test_legacy_markers_upgrade_and_coincident_slots(self):
        self.db.set_schedule(1, "12:30", "UTC")
        self.db._connection.executescript("""
            DROP TABLE job_calendars;
            UPDATE job_schedules SET last_started_local_date='2026-12-20';
            PRAGMA user_version=14;
        """)
        db = SQLiteJobStore(self.path)
        self.addCleanup(db.close)
        self.assertEqual(db.get_schedule(1).last_started_local_date, "2026-12-20")
        now = datetime(2026, 12, 21, 12, 30, tzinfo=UTC)
        rule = db.add_calendar(1, "weekly", "12:30", "UTC", day=1)
        self.assertEqual(db.catalog_summary().scheduled, 1)
        self.assertEqual(len(db.catalog_page(job_id=1, after_id=0)[0].calendars), 1)
        self.assertEqual(rule.due_slot(now), now)
        self.assertIsNotNone(db.create_scheduled_run(1, now, expected_schedule=rule, clock=lambda: now))
        self.assertTrue(all(s.due_slot(now) is None for s in self.db.list_schedules()))
        self.assertEqual(len(self.db.list_runs(1)), 1)

    def test_console_expiry_independent_markers_and_stale_claim(self):
        console = RuntimeConsole(RobotApplication(RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(), platform_provider=Platform(), job_store=self.db))
        def command(args):
            return console.execute("job " + args)[0]
        self.assertIn("SCH1", command("schedule add JOB1 weekly monday 06:00 --expires 2026-12-21"))
        self.assertIn("SCH2", command("schedule add JOB1 monthly 21 07:00"))
        self.assertIn("SCH2", command("schedules JOB1"))
        first, second = self.db.calendars(1)
        now = datetime(2026, 12, 21, 7, tzinfo=UTC)
        self.assertIsNone(first.due_slot(now.replace(day=28)))
        self.assertIn("disabled", command("schedule disable SCH1"))
        self.assertIsNone(self.db.create_scheduled_run(
            1, first.due_slot(now), expected_schedule=first, clock=lambda: now))
        self.assertIsNotNone(self.db.create_scheduled_run(
            1, now, expected_schedule=second, clock=lambda: now))
        self.assertIsNone(self.db.calendars(1)[0].last_started_slot)
        self.assertIn("enabled", command("schedule enable SCH1"))
        self.assertIsNone(self.db.create_scheduled_run(
            1, first.due_slot(now), expected_schedule=first, clock=lambda: now))
        self.assertIn("removed", command("schedule remove SCH1"))
        self.assertEqual(len(self.db.list_schedules()), 1)

    def test_calendar_boundaries(self):
        now = datetime(2027, 1, 1, 6, tzinfo=UTC)
        q = self.db.add_calendar(1, "quarterly", "01:00", "America/Toronto", day=1)
        self.assertEqual(q.due_slot(now), now)
        self.assertIsNone(q.due_slot(now.replace(month=2)))
        repeat = self.db.add_calendar(1, "interval", "06:00", "UTC", day=3, anchor="2027-01-01")
        self.assertIsNone(repeat.due_slot(now.replace(day=2)))
        self.assertEqual(repeat.due_slot(now.replace(day=4)), now.replace(day=4))
        with self.assertRaises(ValueError):
            JobSchedule(1, True, "07:00", "UTC", cadence="weekly", day=8)


class TextTools(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.store = FilesystemJobWorkspaceStore(root / "work")
        db = SQLiteJobStore(root / "jobs.db")
        db.create_job("Development")
        db.create_job("Other")
        self.backend = ScriptedBackend()
        self.app = RobotApplication(RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True), platform_provider=Platform(),
            operator_limits=OperatorLimits(operator_acquisitions=6),
            cognition_backend=self.backend, job_store=db, job_workspace_store=self.store)
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)
        self.text = "☀" * 15998 + "B1: old" + "a" * 15000
        receipt = self.store.write(1, "nested/index.md", "create", self.text)
        self.change = dict(path=receipt.path, expected_version=receipt.content_version,
                           old_text="B1: old", new_text="B1: verified")
        self.store.write(2, "other.md", "create", "B1: private")

    async def test_search_boundary_glob_range_preview_and_publish(self):
        self.backend.calls = [
            ("workspace_glob", dict(job="JOB1", pattern="*.md")),
            ("workspace_search", dict(job="JOB1", query="B1: ", pattern="*")),
            ("workspace_range", dict(job="JOB1", path=self.change["path"], offset_chars=15998, max_chars=7)),
            ("workspace_diff", dict(job="JOB1", **self.change)),
            ("workspace_edit", dict(job="JOB1", **self.change)),
        ]
        await self.app.request_cognition("Find and correct the index")
        glob, search, page, preview, edit = self.backend.results
        self.assertEqual(len(glob["matches"]), 1)
        self.assertEqual([m["offset_chars"] for m in search["matches"]], [15998])
        self.assertEqual(page["content"], "B1: old")
        self.assertFalse(preview["published"])
        self.assertEqual(preview["proposed_version"], edit["content_version"])
        self.assertTrue(edit["durability_confirmed"])
        with self.assertRaises(WorkspaceConflictError):
            self.store.revise(1, **self.change, preview=False)

    async def test_job_read_and_edit_remain_bound(self):
        self.backend.calls = [
            ("workspace_search", dict(pattern="*", query="B1:")),
            ("workspace_edit", self.change),
        ]
        self.app.start_job_run(1)
        await self.app.work_current_job_once()
        self.assertEqual(len(self.backend.results[0]["matches"]), 1)
        self.assertEqual(self.backend.results[1]["status"], "applied")
        self.assertEqual(self.store.read(2, "other.md").content, "B1: private")

    async def test_maximum_unicode_write_and_readback(self):
        self.backend.calls = [("workspace_write", dict(
            job="JOB1", path="large.md", mode="create", content="😀" * 32000))]
        await self.app.request_cognition("Create large.md")
        self.assertEqual(self.backend.results[0]["artifact"]["readback"], "content_match")
        self.assertTrue(self.store.read(1, "large.md").truncated)
        self.assertEqual(OperatorLimits(workspace_read_chars=8000).workspace_read_chars, 8000)

    async def test_cross_owner_argument_fails_closed(self):
        self.backend.calls = [("workspace_edit", dict(self.change, job="JOB2"))]
        self.app.start_job_run(1)
        await self.app.work_current_job_once()
        self.assertEqual(self.backend.results[0]["status"], "rejected")
        self.assertEqual(self.store.read(1, self.change["path"]).content_version,
                         self.change["expected_version"])

    async def test_ambiguous_and_escape_rejected(self):
        with self.assertRaises(WorkspaceConflictError):
            self.store.revise(1, **dict(self.change, old_text="aa"), preview=False)
        self.backend.calls = [("workspace_edit", dict(self.change, job="JOB1", path="../other.md"))]
        await self.app.request_cognition("Edit")
        self.assertEqual(self.backend.results[0]["status"], "rejected")
