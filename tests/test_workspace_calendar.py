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

    def test_weekly_names_and_independent_admission(self):
        from embodied_runtime.jobs.catalog import inspect_catalog
        console = RuntimeConsole(RobotApplication(RobotProfile("test", "Test"), VirtualHardwareBackend(),
            ApplicationOptions(), platform_provider=Platform(), job_store=self.db))
        names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        for day, name in enumerate(names, 1):
            command = f"job schedule add JOB1 weekly {name.upper()} 09:00 --timezone UTC"
            self.assertIn(f"SCH{day}", console.execute(command)[0])
        listing = console.execute("job schedules JOB1")[0]
        def snapshot():
            return inspect_catalog(self.db, '{"job_id":1,"after_job_id":null}')
        before = snapshot()
        job = before["jobs"][0]
        self.assertIn("without a primary schedule or enabled procedure", before["schedule_semantics"])
        self.assertIsNone(job["schedule"])
        self.assertFalse(job["procedure_enabled"])
        self.assertIsNone(job["latest_run"])
        for day, (name, row) in enumerate(zip(names, job["additional_schedules"], strict=True), 1):
            self.assertEqual((row["day"], row["weekday"]), (day, name))
            self.assertIsNone(row["last_started_slot"])
            self.assertRegex(listing, f"SCH{day} weekly day={day} .*weekday={name}")
        now = datetime(2026, 12, 22, 9, tzinfo=UTC)
        rule = self.db.calendars(1)[1]
        self.assertEqual(rule.due_slot(now), now)
        self.assertIsNotNone(self.db.create_scheduled_run(1, now, expected_schedule=rule, clock=lambda: now))
        after = snapshot()["jobs"][0]
        self.assertEqual(after["additional_schedules"][1]["last_started_slot"], now.isoformat())
        self.assertIsNone(after["additional_schedules"][3]["last_started_slot"])
        self.assertEqual(after["latest_run"]["status"], "pending")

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
        from embodied_runtime.jobs.catalog import inspect_catalog
        catalog = inspect_catalog(self.db, '{"job_id":1,"after_job_id":null}')["jobs"][0]
        self.assertEqual(catalog["schedule"]["last_started_date"], "2026-12-21")
        self.assertEqual(catalog["additional_schedules"][0]["last_started_slot"], now.isoformat())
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

    def pair(self):
        receipt = self.store.write(1, "second.md", "create", "before")
        return [self.change, dict(path="second.md", expected_version=receipt.content_version,
                                  old_text="before", new_text="after")]

    async def test_batch_operator_only_and_full_readback(self):
        edits = self.pair()
        self.backend.calls = [
            ("workspace_list", dict(job="JOB1", directory="", cursor=None)),
            ("workspace_edit_many", dict(job="JOB1", edits=edits)),
        ]
        await self.app.request_cognition("Update both JOB1 documents")
        listing, batch = self.backend.results
        self.assertEqual(listing["quota"]["files_remaining"], 126)
        self.assertEqual(listing["quota"]["bytes_used"], len(self.text.encode()) + 6)
        self.assertEqual(batch["status"], "applied")
        self.assertEqual([item["readback"] for item in batch["items"]], ["content_match"]*2)
        self.assertEqual(self.store.read(1, "second.md").content, "after")
        self.assertNotIn("workspace_edit_many", {
            t.name for t in self.app._acquisition_tools_for_episode(job_work=True)})
        self.assertEqual(self.store.quota(3)["files_used"], 0)

    async def test_batch_preflight_no_changes(self):
        from embodied_runtime.workspace_tools import edit_many
        first, second = self.pair()
        for change in [dict(second, expected_version="a"*64), dict(second, path="../b")]:
            result = edit_many(self.store, 1, dict(edits=[first, change]), 32000)
            self.assertEqual(result["status"], "rejected")
            self.assertEqual(result["items"][0]["status"], "untouched")
        for changes, limit in [([first, first], 32000), ([first, second], 12)]:
            with self.assertRaises(ValueError):
                edit_many(self.store, 1, dict(edits=changes), limit)
        self.assertEqual(self.store.read(1, first["path"]).content_version, first["expected_version"])

    async def test_batch_stops_on_concurrent_change(self):
        from unittest.mock import patch
        from embodied_runtime.workspace_tools import edit_many
        changes = self.pair()
        original = self.store.revise
        def race(*args, **kwargs):
            receipt = original(*args, **kwargs)
            if not kwargs["preview"]:
                self.store.write(1, "second.md", "replace", "someone else")
            return receipt
        with patch.object(self.store, "revise", race):
            result = edit_many(self.store, 1, dict(edits=changes), 32000)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(self.store.read(1, "second.md").content, "someone else")

    async def test_local_workspace_investigation_without_prior_run(self):
        self.backend.calls = [
            ("workspace_list", dict(directory="", cursor=None)),
            ("workspace_search", dict(pattern="*", query="B1:")),
            ("workspace_range", dict(path=self.change["path"], offset_chars=15998, max_chars=7)),
        ]
        self.app.start_job_run(1)
        await self.app.work_current_job_once()
        self.assertEqual(self.backend.results[0]["quota"]["files_used"], 1)
        self.assertEqual(self.backend.results[2]["content"], "B1: old")
        self.assertFalse({"inspect_self", "shared_workspace_read", "workspace_edit_many"} &
                         set(self.backend.requests[2][1]))

    async def test_readback_failure_does_not_retry_or_continue(self):
        from unittest.mock import patch
        from embodied_runtime.workspace_tools import edit_many
        changes = self.pair()
        original = self.store._text
        def fail_after_publish(job, path):
            snapshot = original(job, path)
            if "B1: verified" in snapshot[0]:
                raise OSError()
            return snapshot
        with patch.object(self.store, "_text", fail_after_publish):
            batch = edit_many(self.store, 1, dict(edits=changes), 32000)
        self.assertEqual(batch["status"], "verification_incomplete")
        self.assertEqual(batch["items"][0]["readback"], "unavailable")
        self.assertEqual(batch["items"][1]["status"], "untouched")


class ArchiveTests(unittest.TestCase):
    def test_offline_move_and_restore(self):
        from contextlib import closing, redirect_stdout
        from io import StringIO
        from embodied_runtime.workspace_archive import main
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()):
            db = Path(temp) / "jobs.sqlite3"
            db.touch()
            root = db.with_name("jobs-workspaces")
            with closing(FilesystemJobWorkspaceStore(root)) as store:
                version = store.write(16, "record.md", "create", "α"*32000).content_version
                args = [str(db), "16", "record.md", version]
                main(["archive", *args])
                self.assertFalse(root.with_name("jobs-workspaces-archive").exists())
                main(["archive", *args, "--apply"])
                self.assertEqual(store.quota(16)["files_used"], 0)
                main(["restore", *args, "--apply"])
                self.assertEqual(store.read(16, "record.md").content_version, version)

    def test_no_overwrite_stale_or_nested_move(self):
        from contextlib import closing
        from embodied_runtime.jobs.workspace import WorkspaceValidationError
        with tempfile.TemporaryDirectory() as temp, closing(
            FilesystemJobWorkspaceStore(Path(temp)/"active")
        ) as active, closing(FilesystemJobWorkspaceStore(Path(temp)/"archive")) as archive:
            version = active.write(1, "a", "create", "old").content_version
            with self.assertRaises(WorkspaceConflictError):
                active.transfer_offline(archive, 1, "a", "stale")
            with self.assertRaises(WorkspaceValidationError):
                active.transfer_offline(archive, 1, "../a", version)
            archive.write(1, "a", "create", "existing")
            with self.assertRaises(WorkspaceConflictError):
                active.transfer_offline(archive, 1, "a", version)
            self.assertEqual(active.read(1, "a").content, "old")
            self.assertEqual(archive.read(1, "a").content, "existing")
