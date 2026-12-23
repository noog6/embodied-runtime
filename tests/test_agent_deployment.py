"""Exercise real stores using an offline synthetic package and private instance."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime import agent
from embodied_runtime.jobs import JobTriggerType, SQLiteJobStore
from embodied_runtime.memory import SQLiteMemoryStore


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.instance = self.root / "instance"
        self.current = self.instance / "current"
        self.package = self.root / "package"
        shutil.copytree(Path(__file__).resolve().parents[1] / "agents/mira", self.package)
        self.job = self.seed("jobs", 'id="brief"\npurpose="Review"\nprocedure="check"')
        self.memory = self.seed("memories", 'id="org"\nsummary="First fact"')
        self.procedure = self.seed("procedures", 'id="check"\nsteps=["Read state"]')
        self.schedule = self.seed("schedules", 'job="brief"\ntrigger="runtime_ready"')
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def seed(self, category, data):
        path = self.package / "bootstrap" / category / "seed.toml"
        path.parent.mkdir(parents=True)
        path.write_text(data)
        return path

    def apply(self, action="update", **kwargs):
        return agent.deploy(action, self.instance, self.package, **kwargs)

    def jobs(self):
        return SQLiteJobStore(self.current / "data/jobs.sqlite3")

    def test_reapply_preserves_records_and_local_edits(self):
        self.apply("init")
        with self.jobs() as store:
            self.assertFalse(store.get_job(1).enabled)
            self.assertFalse(store.get_trigger(1, JobTriggerType.RUNTIME_READY).enabled)
            self.assertEqual(store.get_procedure(1, "pending")["version"], 1)
            store.review_procedure(1, 1, activate=True)
            store.set_job_enabled(1, True)
            store.create_job("User job")
        self.apply()
        self.assertEqual(self.current.resolve().name, "v1")
        self.memory.write_text('id="org"\nsummary="Revised fact"')
        self.job.write_text(self.job.read_text() + '\nname="New name"')
        self.apply("diff")
        self.assertEqual(self.current.resolve().name, "v1")
        self.apply()
        with self.jobs() as store:
            self.assertEqual([j.name for j in store.list_jobs()], ["New name", "User job"])
            self.assertTrue(store.get_job(1).enabled)
            self.assertEqual(store.get_procedure(1, "pending")["version"], 2)
        with SQLiteMemoryStore(self.current / "data/memory.sqlite3") as memory:
            self.assertEqual(memory.get_memory(1).record.summary, "First fact")
            self.assertIsNone(memory.get_memory(2))
        self.assertEqual(json.loads((self.current / "deployment.json").read_text())["version"], 2)
        self.assertTrue((self.instance / "v1/data/jobs.sqlite3").exists())

    def test_rejects_overwrite_duplicate_and_partial_init(self):
        duplicate = self.job.with_name("duplicate.toml")
        duplicate.write_text(self.job.read_text())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.apply("init")
        self.assertFalse(self.instance.exists())
        duplicate.unlink()
        self.apply("init")
        with self.assertRaises(FileExistsError):
            self.apply("init")
        with agent._lock(self.instance), self.assertRaises(BlockingIOError):
            self.apply()

    def test_conflicting_edits_leave_active_database_intact(self):
        self.apply("init")
        with self.jobs() as db:
            db.update_job_definition(1, name="Local")
        self.job.write_text(self.job.read_text() + '\nname="Upstream"')
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.apply()
        with self.jobs() as db:
            self.assertEqual(db.get_job(1).name, "Local")
        self.assertEqual(self.current.resolve().name, "v1")

    def test_pending_review_and_procedure_revision(self):
        self.apply("init")
        self.procedure.write_text('id="check"\nsteps=["Inspect evidence"]')
        with self.assertRaisesRegex(ValueError, "pending"):
            self.apply()
        with self.jobs() as db:
            db.review_procedure(1, 1, activate=True)
        self.apply()
        with self.jobs() as db:
            self.assertEqual(db.get_procedure(1, "active")["version"], 1)
            self.assertEqual(db.get_procedure(1, "pending")["version"], 2)

    def test_schedule_conflict_and_retirement(self):
        self.schedule.write_text('job="brief"\nlocal_time="08:00"')
        self.apply("init")
        with self.jobs() as db:
            db.set_schedule(1, "07:30", "UTC")
        self.schedule.write_text('job="brief"\nlocal_time="09:00"')
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.apply()
        self.schedule.unlink()
        self.job.unlink()
        self.apply()
        with self.jobs() as db:
            self.assertEqual(db.get_schedule(1).local_time, "07:30")

    def test_review_policy_and_local_configuration(self):
        self.apply("init")
        local = self.current / "definition/runtime.toml"
        local.write_text(local.read_text() + "\n# local setting\n")
        (self.package / "authority.toml").write_text("version=1")
        with self.assertRaisesRegex(ValueError, "policy"):
            self.apply()
        self.apply(approve_policy=True)
        self.assertIn("local setting", local.read_text())
        upstream = self.package / "runtime.toml"
        upstream.write_text(upstream.read_text() + "\n# new setting\n")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.apply()

    def test_template_cannot_silently_replace_working_runtime(self):
        upstream = self.package / "runtime.toml"
        template = upstream.read_text() + "\nauto_continue = false\n"
        working = template.replace('cognition = "none"', 'cognition = "openai-responses"')
        working += ('\n[cognition]\nmodel = "private-model"\n[initiative]\nenabled = true\n'
                    '[sms]\nenabled = true\n')
        upstream.write_text(working)
        self.apply("init")
        with self.jobs() as store:
            store.create_job("Keep me")
        upstream.write_text(template.replace("false", "true"))
        original = self.current.resolve()
        output = io.StringIO()
        with redirect_stdout(output):
            self.apply("diff")
        with self.assertRaisesRegex(ValueError, "runtime-config"):
            self.apply(approve_policy=True)
        self.assertEqual(original, self.current.resolve())
        self.assertFalse((self.instance / "v2").exists())
        for field in ("runtime.cognition", "cognition.model", "jobs.auto_continue",
                      "initiative.enabled", "sms.enabled", "--runtime-config"):
            self.assertIn(field, output.getvalue())
        self.assertNotIn("private-model", output.getvalue())

        reviewed = self.root / "host.toml"
        reviewed.write_text(working.replace("false", "true"))
        for command in ("diff", "update"):
            agent.main([command, str(self.instance), str(self.package),
                        "--runtime-config", str(reviewed)])
        self.assertEqual((original / "definition/runtime.toml").read_text(), working)
        _, args, _ = agent.cli.parse_launch_arguments(agent.instance_arguments(self.instance))
        self.assertEqual(args.cognition, "openai-responses")
        self.assertEqual(args.cognition_model, "private-model")
        self.assertTrue(args.sms_enabled and args.initiative and args.jobs_auto_continue)
        with self.jobs() as store:
            self.assertEqual(store.get_job(2).name, "Keep me")
        self.apply()
        self.assertEqual(self.current.resolve().name, "v2")
        (self.package / "charter.md").write_text("Updated instructions")
        self.apply()
        self.assertEqual((self.current / "definition/runtime.toml").read_bytes(), reviewed.read_bytes())
        upstream.write_text(template)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.apply()
        self.apply(runtime_config=reviewed)
        self.assertEqual((self.current / "definition/runtime.toml").read_bytes(), reviewed.read_bytes())

    def test_comment_only_runtime_edit_needs_no_selection(self):
        self.apply("init")
        upstream = self.package / "runtime.toml"
        upstream.write_text(upstream.read_text() + "\n# Clarify the defaults\n")
        self.apply()
        self.assertEqual((self.current / "definition/runtime.toml").read_bytes(), upstream.read_bytes())

    def test_explicit_runtime_selection_still_validates(self):
        self.apply("init")
        upstream = self.package / "runtime.toml"
        upstream.write_text(upstream.read_text() + "\nauto_continue = true\n")
        invalid = self.root / "bad.toml"
        invalid.write_text(upstream.read_text().replace("true", '"invalid"'))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.apply(runtime_config=invalid)
        self.assertEqual(self.current.resolve().name, "v1")
        link = self.root / "linked.toml"
        link.symlink_to(upstream)
        with self.assertRaisesRegex(ValueError, "linked"):
            self.apply(runtime_config=link)
        (self.package / "authority.toml").write_text("version=1")
        with self.assertRaisesRegex(ValueError, "policy"):
            self.apply(runtime_config=upstream)
        self.apply(runtime_config=upstream, approve_policy=True)
        self.assertEqual((self.current / "definition/runtime.toml").read_bytes(), upstream.read_bytes())

    def test_failed_publication_and_unmanaged_paths(self):
        self.apply("init")
        charter = self.package / "charter.md"
        charter.write_text("new")
        with patch.object(Path, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.current.resolve().name, "v1")
        charter.unlink()
        charter.symlink_to(self.root / "secret")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.apply()

    def test_managed_launch_is_derived_from_published_definition(self):
        self.apply("init")
        with patch.object(agent.cli, "main", return_value=0) as launch:
            agent.main(["run", str(self.instance), "--no-local-console"])
            _, args, _ = agent.cli.parse_launch_arguments(launch.call_args.args[0])
            deployment = launch.call_args.kwargs["deployment"]
            self.assertEqual(set(deployment), {"version", "runtime_revision", "package_revision"})
            self.assertEqual(deployment["version"], 1)
            self.assertEqual(set(args.instruction_digests), {"Charter", "Operating principles"})
            self.assertFalse(args.local_console_enabled)
            self.assertIn("Operating principles", args.startup_prompt)
            self.assertEqual(args.jobs_database_path, (self.current / "data/jobs.sqlite3").resolve())
