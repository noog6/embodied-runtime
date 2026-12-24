from datetime import UTC, datetime
import asyncio
from dataclasses import replace
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.body.virtual import VirtualBodyBackend
from embodied_runtime.cli import build_parser, build_platform_monitor_policy
from embodied_runtime.cognition import CognitionError
from embodied_runtime.console import AsyncLineTerminal, RuntimeConsole, run_console_session
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import (
    FilesystemJobWorkspaceStore, JobRunStatus, JobTarget, JobTriggerType, SQLiteJobStore,
)
from embodied_runtime.memory import SQLiteMemoryStore
from embodied_runtime.profile import RobotProfile
from embodied_runtime.sensing.camera import CameraBackend, CameraFrame
from tests.test_platform import snapshot


TEST_INSTANT = datetime(2026, 1, 1, tzinfo=UTC)

class CountingProvider:
    def __init__(self, samples):
        self.samples = iter(samples)
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return next(self.samples)


class FakeTerminal:
    def __init__(self, lines):
        self.lines = iter(lines)
        self.output = ""

    def write(self, text):
        self.output += text

    async def read_line(self, prompt):
        self.write(prompt)
        return next(self.lines)


class TtyStringIO(io.StringIO):
    def __init__(self, is_tty=True):
        super().__init__()
        self._is_tty = is_tty

    def isatty(self):
        return self._is_tty


JPEG = b"\xff\xd8console-jpeg\xff\xd9"


class FakeCamera(CameraBackend):
    identifier = "fake-camera"
    is_physical = True

    def __init__(self):
        self.running = False
        self.captures = 0
        self.capture_error = None

    @property
    def is_running(self):
        return self.running

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def capture_frame(self):
        self.captures += 1
        if self.capture_error is not None:
            raise self.capture_error
        return CameraFrame(JPEG, "image/jpeg", 640, 480, 1)


class ConsoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.first = snapshot(
            hostname="old-host", model="Test Board", uptime_seconds=93784,
            load_averages=(0.1, 0.2, 0.3),
            memory_total_bytes=415 * 1024 * 1024,
            memory_available_bytes=260 * 1024 * 1024,
            cpu_temperature_celsius=39.24, captured_monotonic=10,
        )
        self.provider = CountingProvider([self.first, self.first])
        self.app = RobotApplication(
            RobotProfile("test", "Test Robot"), VirtualHardwareBackend(),
            ApplicationOptions(startup_prompt="secret words"),
            platform_provider=self.provider,
            body_backend=VirtualBodyBackend(),
        )
        await self.app.start()
        self.console = RuntimeConsole(self.app, monotonic=lambda: 11.75)

    async def asyncTearDown(self):
        await self.app.stop()

    def test_prompt_and_heading_derive_from_profile(self):
        self.assertEqual(self.console.prompt, "test> ")
        self.assertEqual(self.console.heading, "Test Robot Runtime Console")

    async def test_jobs_lists_latest_run_ids_active_statuses_and_finish_times(self):
        self.assertEqual(self.console.execute("jobs")[0], "Jobs\n  persistence:   disabled")
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteJobStore(Path(temporary) / "jobs.sqlite3", clock=lambda: TEST_INSTANT)
            app = RobotApplication(
                RobotProfile("jobs", "Jobs Robot"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]), job_store=store,
            )
            await app.start()
            try:
                console = RuntimeConsole(app)
                self.assertEqual(console.execute("jobs")[0], "Jobs\n  none")
                finished = store.create_job("Review logs", target=JobTarget("agent", "mira"))
                pending = store.create_job("Check power", enabled=False)
                running = store.create_job("Check surroundings")
                store.create_job("Check communications")
                run = store.create_run(finished.id)
                store.transition_run(run.id, JobRunStatus.RUNNING)
                store.transition_run(run.id, JobRunStatus.FAILED)
                store.create_run(pending.id)
                current = store.create_run(running.id)
                store.transition_run(current.id, JobRunStatus.RUNNING)

                report, _ = await console.execute_async("jobs")
                self.assertEqual(report.splitlines(), [
                    "Jobs",
                    "  JOB       STATE     LAST RUN        FINISHED AT (UTC)    TITLE",
                    "  JOB1      enabled   RUN1            2026-01-01 00:00:00  Review logs",
                    "  JOB2      disabled  RUN2 (pending)  -                    Check power",
                    "  JOB3      enabled   RUN3 (running)  -                    Check surroundings",
                    "  JOB4      enabled   -               -                    Check communications",
                ])
                store.transition_run(current.id, JobRunStatus.COMPLETED)
                self.assertIn(
                    "  JOB3      enabled   RUN3            2026-01-01 00:00:00  Check surroundings",
                    console.execute("jobs")[0],
                )
                self.assertIn("target:        agent:mira", console.execute("job show JOB1")[0])
            finally:
                await app.stop()

    async def test_job_definition_and_manual_lifecycle_commands(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteJobStore(Path(temporary) / "jobs.sqlite3")
            workspaces = FilesystemJobWorkspaceStore(Path(temporary) / "jobs-workspaces")
            app = RobotApplication(
                RobotProfile("jobs", "Jobs Robot"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]), job_store=store,
                job_workspace_store=workspaces,
            )
            await app.start()
            console = RuntimeConsole(app)
            self.assertEqual(
                console.execute(
                    'job add "Review logs" --description "Full description" '
                    '--target agent:mira'
                )[0],
                "Added JOB1: Review logs.",
            )
            self.assertEqual(console.execute("job disable JOB1")[0], "JOB1 disabled.")
            self.assertIn("disabled", console.execute("job start JOB1")[0])
            self.assertEqual(console.execute("job enable JOB1")[0], "JOB1 enabled.")
            self.assertIn("Started JOB1 as RUN1", console.execute("job start JOB1")[0])
            current = console.execute("job current")[0]
            self.assertIn("job:           JOB1", current)
            self.assertIn("target:        agent:mira", current)
            self.assertIn("task_status:   running", current)
            self.assertEqual(console.execute('job complete "Reviewed logs"')[0],
                             "Job RUN1 completed.")
            exact = console.execute("job result RUN1")[0]
            self.assertIn("job:           JOB1 (Review logs)", exact)
            self.assertIn("status:        completed", exact)
            self.assertIn("summary:       Reviewed logs", exact)
            self.assertIn("report:        none", exact)

            console.execute('job add "Failure"')
            console.execute("job start JOB2")
            self.assertEqual(console.execute('job fail "sensor error"')[0],
                             "Job RUN2 failed.")
            self.assertIn("RUN1", console.execute("job latest-result JOB1")[0])
            self.assertIn("summary:       sensor error",
                          console.execute("job result RUN2")[0])
            console.execute('job add "Stop"')
            console.execute("job start JOB3")
            self.assertEqual(console.execute("job stop")[0], "Job RUN3 stopped.")
            self.assertEqual(console.execute("job current")[0], "Current Job\n  none")
            interrupted = store.create_run(1)
            store.transition_run(interrupted.id, JobRunStatus.INTERRUPTED)
            runs = console.execute("job runs JOB1")[0]
            self.assertIn(f"RUN{interrupted.id}", runs)
            self.assertIn("interrupted", runs)
            interrupted_result = console.execute(
                f"job result RUN{interrupted.id}"
            )[0]
            self.assertIn("status:        interrupted", interrupted_result)
            self.assertIn("report:        none", interrupted_result)
            self.assertIn("RUN1", console.execute("job latest-result JOB1")[0])
            self.assertIn("invalid name, description, or target",
                          console.execute('job add Bad --target malformed')[0])
            workspaces.write(1, "artifacts/report.md", "create", "hello 😀")
            files = console.execute("job files JOB1 artifacts")[0]
            self.assertIn("artifacts/report.md", files)
            self.assertNotIn(str(Path(temporary)), files)
            artifact = console.execute("job file JOB1 artifacts/report.md 1")[0]
            self.assertIn("job:           JOB1", artifact)
            self.assertIn("content_version:", artifact)
            self.assertTrue(artifact.endswith("ello 😀"))
            await app.stop()

    async def test_job_runtime_ready_trigger_command_and_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteJobStore(Path(temporary) / "jobs.sqlite3")
            app = RobotApplication(
                RobotProfile("jobs", "Jobs Robot"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]), job_store=store,
            )
            await app.start()
            job = store.create_job("Inspect capabilities")
            console = RuntimeConsole(app)
            self.assertEqual(
                console.execute(f"job trigger JOB{job.id} runtime_ready")[0],
                f"Configured JOB{job.id} trigger runtime_ready.",
            )
            self.assertIn("runtime_ready: enabled=true",
                          console.execute(f"job trigger JOB{job.id}")[0])
            self.assertIsNotNone(store.get_trigger(job.id, JobTriggerType.RUNTIME_READY))
            await app.stop()

    async def test_job_update_preserves_owned_state_and_guards_current_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteJobStore(Path(temporary) / "jobs.sqlite3")
            workspaces = FilesystemJobWorkspaceStore(Path(temporary) / "jobs-workspaces")
            app = RobotApplication(
                RobotProfile("jobs", "Jobs Robot"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]), job_store=store,
                job_workspace_store=workspaces,
            )
            await app.start()
            console = RuntimeConsole(app)
            console.execute(
                'job add "Nightly Self Log Reviewer" --description "Original" '
                '--target agent:mira'
            )
            original = store.get_job(1)
            store.set_schedule(1, "23:30", "UTC")
            historical = store.create_scheduled_run(1, "2026-09-25")
            historical = store.transition_run(historical.id, JobRunStatus.RUNNING)
            historical = store.transition_run(
                historical.id, JobRunStatus.COMPLETED, outcome_summary="Reviewed"
            )
            trigger = store.set_trigger(1, JobTriggerType.RUNTIME_READY)
            workspaces.write(1, "notes/review.md", "create", "preserved content")

            self.assertIn("Started JOB1", console.execute("job start JOB1")[0])
            for options in (
                '--title "New title"',
                '--description "New instructions"',
                '--title "New title" --description "New instructions"',
                '--description "New instructions" --title "New title"',
            ):
                with self.subTest(active_run_options=options):
                    self.assertEqual(
                        console.execute(f"job update JOB1 {options}")[0],
                        "Unable to update JOB1: its current JobRun is still active.",
                    )
                    self.assertEqual(store.get_job(1), original)
            self.assertEqual(console.execute("job complete")[0], "Job RUN2 completed.")
            runs = store.list_runs(1)
            schedule = store.get_schedule(1)

            response, _ = await console.execute_async(
                'job update JOB1 --title "  Check my embodiment  "'
            )
            self.assertEqual(response, "Updated JOB1 title.")
            self.assertEqual(store.get_job(1).description, "Original")
            self.assertIn("Check my embodiment", console.execute("jobs")[0])
            self.assertIn("name:          Check my embodiment", console.execute("job show JOB1")[0])

            self.assertEqual(
                console.execute(
                    'job update JOB1 --description "  Updated nightly review instructions.  "'
                )[0],
                "Updated JOB1 description.",
            )

            updated = store.get_job(1)
            self.assertEqual(updated.description, "Updated nightly review instructions.")
            self.assertEqual(updated.name, "Check my embodiment")
            for options, title, description in (
                ('--title "Check body state" --description "Inspect the body."',
                 "Check body state", "Inspect the body."),
                ('--description "Inspect the runtime." --title "Check runtime"',
                 "Check runtime", "Inspect the runtime."),
            ):
                with self.subTest(options=options):
                    self.assertEqual(console.execute(f"job update JOB1 {options}")[0],
                                     "Updated JOB1 title and description.")
                    updated = store.get_job(1)
                    self.assertEqual((updated.name, updated.description), (title, description))
            self.assertEqual(console.execute('job update JOB1 --description "--title"')[0],
                             "Updated JOB1 description.")
            self.assertEqual(store.get_job(1).description, "--title")
            self.assertEqual(console.execute('job update JOB1 --description ""')[0],
                             "Updated JOB1 description.")
            updated = store.get_job(1)
            self.assertEqual(updated.description, "")
            self.assertEqual(updated.name, "Check runtime")
            self.assertEqual(updated.id, original.id)
            self.assertEqual(updated.enabled, original.enabled)
            self.assertEqual(updated.target, original.target)
            self.assertEqual(updated.created_at, original.created_at)
            self.assertGreater(updated.updated_at, original.updated_at)
            self.assertEqual(schedule.last_started_local_date, "2026-09-25")
            self.assertEqual(store.get_schedule(1), schedule)
            self.assertEqual(store.get_trigger(1, JobTriggerType.RUNTIME_READY), trigger)
            self.assertIn(historical, runs)
            self.assertEqual(store.list_runs(1), runs)
            self.assertEqual(workspaces.read(1, "notes/review.md").content,
                             "preserved content")

            usage = ("Usage: job update JOB<n> [--title <text>] [--description <text>] "
                     "(at least one option required).")
            for malformed in (
                "job update", "job update JOB1", "job update JOB1 --description",
                "job update JOB1 --title", "job update JOB1 --title --description",
                'job update JOB1 --name "x"',
                'job update JOB1 --description --unknown',
                'job update JOB1 --description "x" --target agent:mira',
                'job update JOB1 --title "x" --description',
                'job update JOB1 --title "x" --title "y"',
                'job update JOB1 --description "x" --description "y"',
                'job update NOTAJOB --description "x"',
            ):
                with self.subTest(command=malformed):
                    self.assertEqual(console.execute(malformed)[0], usage)
                    self.assertEqual(store.get_job(1), updated)
            self.assertEqual(
                console.execute('job update JOB1 --description "Would change" --title ""')[0],
                "Unable to update JOB1: name must not be empty.",
            )
            self.assertEqual(store.get_job(1), updated)
            self.assertEqual(
                console.execute('job update JOB99 --description "x"')[0],
                "Job not found: JOB99.",
            )
            await app.stop()

    def test_help_is_exact_and_alias_matches(self):
        expected = (
            "Commands\n"
            "  status                         Show current runtime overview\n"
            "  cost budget                    Show today’s runtime allowance and routine work status\n"
            "  cost [session]                 Show costs today or this session\n"
            "  cost jobs|models [days]        Group costs over 1-90 days (default today)\n"
            "  cost job JOB<n>|run RUN<n>     Inspect retained costs for a Job or Run\n"
            "  cost history <1-90>            Compare daily costs including today\n"
            "  platform                       Show current host platform state\n"
            "  hardware                       Show robot hardware backend\n"
            "  body                           Show current body state\n"
            "  body orient <yaw> <pitch>      Set semantic body orientation\n"
            "  camera status                  Show configured camera resource\n"
            "  camera capture <output_path>   Capture one JPEG to an explicit path\n"
            "  presence                       Show current presence state\n"
            "  simulate presence <on|off>     Inject virtual presence\n"
            "  ask <message>                  Send one text cognition request\n"
            "  voice                          Start one bounded voice session\n"
            "  memory                         Show working-memory metadata\n"
            "  jobs                           List all Jobs with their latest Run\n"
            "  findings [query]               List or search durable Findings\n"
            "  finding show FIND<n>           Show one Finding and its provenance\n"
            "  job assign <request>           Authorize one agent-selected report assignment\n"
            "  job notify JOB<n> completed|power_attention_required|power_recovered sms once|each <hours 1-168>\n"
            "  job notices JOB<n>             Inspect finite SMS notices and receipts\n"
            "  job unnotify N<n>              Cancel one notice without disabling its Job\n"
            "  job show JOB<n>                Show one Job and its assignment\n"
            "  job runs JOB<n>                List durable occurrences of one Job\n"
            "  job responses                  Preview ten recent assistant responses\n"
            "  job save-response JOB<n> CONV<n> <path>   Create from retained text\n"
            "  job files JOB<n> [directory]   List one Workspace directory level\n"
            "  job file JOB<n> <path> [offset] Read bounded Workspace text\n"
            "  job result RUN<n>              Show one durable JobRun result\n"
            "  job latest-result JOB<n>       Show latest completed JobRun result\n"
            "  job add <name> [options]       Add an enabled Job definition\n"
            "  job update JOB<n> [--title <text>] [--description <text>] "
            "(at least one option required)\n"
            "  job enable|disable JOB<n>      Change Job definition state\n"
            "  job simulation candidates RUN<n>  Inspect one recorded training comparison\n"
            "  job simulation budget          Show daily time and cognition usage\n"
            "  job simulation research JOB<n>  Summarize retained gait research\n"
            "  job simulation history JOB<n> [RUN<n>]  Show recent experiment attempts\n"
            "  job simulation campaign        Create, start, pause, resume, stop, status or report\n"
            "  job simulation campaign preview|delegate|revoke JOB<n> RUN<n> [preview-id]\n"
            "  job simulation start [--adaptive]  Start one simulation-only motor skills run\n"
            "  job procedure experiment       Create disabled unscheduled experiment Job\n"
            "  job procedure show|enable|disable JOB<n>\n"
            "  job procedure activate|reject JOB<n> PROC<version>\n"
            "  job procedure snapshot RUN<n>  Inspect retained snapshot and feedback\n"
            "  job procedure compare JOB<n>   Queue exact active/pending comparison\n"
            "  job procedure trials JOB<n>    List bounded comparisons\n"
            "  job procedure trial TRIAL<n> [--details]  Inspect recommendation or full evidence\n"
            "  job procedure seed JOB<n> --name <text> --purpose <text> --applicability <text> --required-capabilities <text> --steps <text> --verification <text> --stopping-conditions <text> [--source RUN<n>]\n"
            "  job focus show|enable|disable JOB<n>\n"
            "  job focus seed JOB<n> RUN<n> --question <text> [--status open|blocked] [--blocker <text>]\n"
            "  job focus clear JOB<n> --reason <text>\n"
            "  job focus snapshot RUN<n>      Show fixed occurrence focus context\n"
            "  job start JOB<n>               Start a JobRun and bounded Task\n"
            "  job precheck JOB<n> [minutes [--ignore-vision-failures]|off]  Inspect or limit repeat startup reviews\n"
            "  job schedule JOB<n> [daily HH:MM [--timezone ZONE]]\n"
            "  job schedule JOB<n> hourly [--minute M] [--timezone ZONE]\n"
            "  job schedule add JOB<n> daily|weekly|monthly|quarterly|interval|hourly ...\n"
            "  job schedules JOB<n>           List primary and additional schedules\n"
            "  job schedule enable|disable|remove SCH<n>\n"
            "  job unschedule JOB<n>          Remove only the primary schedule\n"
            "  job work [RUN<n>]              Perform one bounded Job work episode\n"
            "  job current                    Show current JobRun and Task\n"
            "  job complete [RUN<n>] [summary] Complete one exact JobRun\n"
            "  job fail [RUN<n>] <error-summary> Fail one exact JobRun\n"
            "  job stop [RUN<n>] [summary]    Stop one exact JobRun\n"
            "  memory clear                   Clear session working memory\n"
            "  memory persistent              Show persistent-memory state\n"
            "  memory entity add <entity_type> <canonical_name> Create a durable entity\n"
            "  memory entity find <name>       Exact entity lookup alias\n"
            "  memory alias add <ENTn> <alias> Add a durable entity alias\n"
            "  memory find <name>              Exact entity and memory lookup\n"
            "  memory add <kind> <summary> [options] Create a durable text memory\n"
            "  memory show <MEMn>              Show one durable memory\n"
            "  memory list <ENTn>              List an entity's memories\n"
            "  goal                           Show current active goal\n"
            "  goal clear                     Clear current active goal\n"
            "  attention                      Show initiative attention state\n"
            "  followup                       Show pending temporal follow-up\n"
            "  followup clear                 Cancel pending temporal follow-up\n"
            "  runs                           List recent recorded runs\n"
            "  run show R<n>                  Show one recorded run\n"
            "  run grep R<n> <text>           Search one run's runtime log\n"
            "  help                           Show this help\n"
            "  quit                           Stop the console and runtime\n"
            "  exit                           Stop the console and runtime"
        )
        self.assertEqual(self.console.execute("help"), (expected, False))
        self.assertEqual(self.console.execute("?"), (expected, False))

    def _write_run(self, root, number, *, status="completed", exit_code=0,
                   ended_at="2026-01-01T00:01:04+00:00"):
        directory = root / f"R{number}"
        directory.mkdir()
        metadata = {
            "schema_version": 1, "run_id": f"R{number}", "run_number": number,
            "started_at": "2026-01-01T00:00:00+00:00", "ended_at": ended_at,
            "status": status, "exit_code": exit_code, "profile": "test",
            "hardware": "virtual", "config_source": None,
        }
        (directory / "run.json").write_text(json.dumps(metadata))
        return directory

    def test_run_browser_lists_numeric_bounded_history_and_started_truth(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number in range(1, 23):
                self._write_run(root, number)
            started = json.loads((root / "R22" / "run.json").read_text())
            started.update(status="started", ended_at=None, exit_code=None)
            (root / "R22" / "run.json").write_text(json.dumps(started))
            (root / "notes").mkdir()
            console = RuntimeConsole(self.app, history_root=root)
            report = console.execute("runs")[0]
            identities = [line.split()[0] for line in report.splitlines()[1:21]]
            self.assertEqual(identities, [f"R{n}" for n in range(22, 2, -1)])
            self.assertIn("2 older runs not shown", report)
            self.assertIn("R22   started", report)
            self.assertIn("  -", report)
            self.assertNotIn("running", report)
            self.assertIn("00:01:04", report)

    def test_run_show_validates_and_grep_is_literal_bounded_and_read_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = self._write_run(root, 2)
            log = "prefix [APP] Keep Case\n" + "\n".join(
                f"line {index} [APP]" for index in range(51)
            ) + "\n"
            (directory / "runtime.log").write_text(log)
            before_metadata = (directory / "run.json").read_bytes()
            before_log = (directory / "runtime.log").read_bytes()
            console = RuntimeConsole(self.app, history_root=root)
            memory_before = self.app.working_memory.snapshot()
            state_before = self.app.runtime_state
            shown = console.execute("run show r2")[0]
            for value in ("schema:        1", "status:        completed",
                          "exit_code:     0", "profile:       test",
                          "hardware:      virtual", "config_source: none"):
                self.assertIn(value, shown)
            result = console.execute('run grep R2 "[app]"')[0]
            self.assertIn("1: prefix [APP] Keep Case", result)
            self.assertEqual(sum(line.startswith("  ") and ": " in line
                                 for line in result.splitlines()), 50)
            self.assertIn("more matches not shown", result)
            self.assertEqual(before_metadata, (directory / "run.json").read_bytes())
            self.assertEqual(before_log, (directory / "runtime.log").read_bytes())
            self.assertEqual(self.app.working_memory.snapshot(), memory_before)
            self.assertIs(self.app.runtime_state, state_before)

    def test_run_browser_reports_safe_failures_and_usage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            console = RuntimeConsole(self.app, history_root=root)
            self.assertEqual(console.execute("runs")[0], "Run history\n  none")
            self.assertEqual(console.execute("run show R99")[0], "Run R99 not found.")
            for identity in ("R0", "R-1", "foo", "../R2"):
                self.assertEqual(console.execute(f"run show {identity}")[0],
                                 "Usage: run show R<n>.")
            self.assertEqual(console.execute("run grep R2")[0],
                             "Usage: run grep R<n> <text>.")
            self.assertEqual(console.execute("runs extra")[0], "Usage: runs.")
            directory = root / "R7"
            directory.mkdir()
            self.assertEqual(console.execute("run show R7")[0],
                             "Run R7 metadata unavailable.")
            (directory / "run.json").write_text("not json")
            self.assertEqual(console.execute("run show R7")[0],
                             "Run R7 metadata is invalid.")
            (directory / "run.json").write_text(json.dumps({"schema_version": 2}))
            self.assertIn("unsupported schema version 2", console.execute("run show R7")[0])
            self.assertEqual(console.execute("run grep R7 text")[0],
                             "Run R7 runtime log unavailable.")

    def test_memory_metadata_and_clear_leave_runtime_state_untouched(self):
        self.app.working_memory.append("one", "answer", completed_at=TEST_INSTANT)
        self.app.working_memory.append("two", "answer", completed_at=TEST_INSTANT)
        state = self.app.runtime_state
        report, stop = self.console.execute("memory")
        self.assertFalse(stop)
        self.assertEqual(report, (
            "Working memory\n"
            "  turns:         2\n"
            "  capacity:      6\n"
            "  text_limit:    2000"
        ))
        self.assertEqual(self.console.execute("memory clear"), (
            "Working memory\n  cleared:       2\n  turns:         0", False
        ))
        self.assertIs(self.app.runtime_state, state)
        self.assertEqual(self.app.working_memory.snapshot(), ())

    def test_persistent_commands_are_safe_when_unconfigured(self):
        self.assertIn("unconfigured", self.console.execute("memory persistent")[0])
        self.assertEqual(self.console.execute('memory find "Gordon"')[0],
                         "Persistent memory is unconfigured.")

    async def test_persistent_console_round_trip_across_two_applications(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "memory.sqlite3"
            first_app = RobotApplication(
                RobotProfile("restart", "Restart"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]),
                persistent_memory_store=SQLiteMemoryStore(database),
            )
            await first_app.start()
            first = RuntimeConsole(first_app)
            self.assertEqual(
                first.execute("memory entity add person")[0],
                "Usage: memory entity add <entity_type> <canonical_name>.",
            )
            self.assertEqual(
                first.execute("memory add fact")[0],
                "Usage: memory add <kind> <summary> [options].",
            )
            self.assertIn("ENT1", first.execute('memory entity add person "Nick"')[0])
            self.assertIn("ENT2", first.execute('memory entity add object "Gordon"')[0])
            first.execute('memory alias add ENT2 "stuffed seal"')
            first.execute('memory alias add ENT2 "plush seal"')
            fact = first.execute(
                'memory add fact "Nick prefers vi." --link ENT1:subject '
                '--predicate preferred_editor --value vi --source-kind operator_statement '
                '--source-label Nick'
            )[0]
            relationship = first.execute(
                'memory add relationship "Gordon is Nick\'s white stuffed seal." '
                '--link ENT2:subject --link ENT1:owner --source-kind operator_statement '
                '--source-label Nick'
            )[0]
            self.assertIn("MEM1", fact)
            self.assertIn("MEM2", relationship)
            self.assertIn("ENT2", first.execute('memory find "stuffed seal"')[0])
            await first_app.stop()
            with self.assertRaises(Exception):
                first_app.persistent_memory.get_entity(1)

            second_app = RobotApplication(
                RobotProfile("restart", "Restart"), VirtualHardwareBackend(),
                platform_provider=CountingProvider([self.first, self.first]),
                persistent_memory_store=SQLiteMemoryStore(database),
            )
            await second_app.start()
            second = RuntimeConsole(second_app)
            gordon = second.execute('memory find "Gordon"')[0]
            alias = second.execute('memory find "PLUSH   SEAL"')[0]
            nick = second.execute('memory find "Nick"')[0]
            self.assertIn("ENT2", gordon)
            self.assertIn("MEM2 relationship", gordon)
            self.assertIn("ENT2", alias)
            self.assertIn("ENT1", nick)
            self.assertIn("MEM1 fact", nick)
            shown = second.execute("memory show MEM1")[0]
            self.assertIn("preferred_editor", shown)
            self.assertIn("operator_statement", shown)
            self.assertIn("ENT1  subject", shown)
            self.assertIn("Nick prefers vi.", second.execute("memory list ENT1")[0])
            self.assertEqual(second.execute('memory find "Gordan"')[0],
                             "No exact persistent-memory entity match.")
            for invalid in ("memory show MEM0", "memory list E2",
                            'memory add fact "x" --link BAD',
                            'memory add fact "x" --confidence 20'):
                self.assertIn("failed", second.execute(invalid)[0].lower())
            await second_app.stop()

    def test_goal_show_and_clear_preserve_state_and_memory(self):
        state = self.app.runtime_state
        self.app.working_memory.append("old", "history", completed_at=TEST_INSTANT)
        memory = self.app.working_memory.snapshot()
        self.assertEqual(self.console.execute("goal"), (
            "Active goal\n  state:         none", False
        ))
        self.app.set_goal("keep watching")
        self.assertEqual(self.console.execute("goal"), (
            "Active goal\n  state:         active\n  id:            G1\n  description:   keep watching", False
        ))
        self.assertEqual(self.console.execute("goal clear"), (
            "Active goal\n  cleared:       true", False
        ))
        self.assertIsNone(self.app.active_goal)
        self.assertIs(self.app.runtime_state, state)
        self.assertEqual(self.app.working_memory.snapshot(), memory)
        self.assertTrue(self.app.events.is_running)

    def test_attention_diagnostics_are_explicit_and_not_in_status(self):
        report, stop = self.console.execute("attention")
        self.assertFalse(stop)
        self.assertIn("autonomous_enabled: false", report)
        self.assertIn("autonomous_state: disabled", report)
        self.assertIn("Operator lane\n  id:            none", report)
        self.assertIn("Autonomous lane\n  id:            none", report)
        self.assertIn("Last episode\n  id:            none", report)
        self.assertIn("Last autonomous initiative", report)
        self.assertNotIn("Attention", self.console.execute("status")[0])

    async def test_ask_uses_raw_payload_and_displays_response(self):
        calls = []

        async def request(message, *, interaction=None):
            calls.append((message, interaction))
            return "cognition online"

        self.app.request_cognition = request  # type: ignore[method-assign]
        report, stop = await self.console.execute_async("ask What's  happening today?")
        from embodied_runtime.interaction import CONSOLE_DIALOGUE
        self.assertEqual(calls, [("What's  happening today?", CONSOLE_DIALOGUE)])
        self.assertEqual(report, "Test Robot: cognition online")
        self.assertFalse(stop)

    def test_local_commands_have_administrative_interaction_identity(self):
        from embodied_runtime.interaction import CONSOLE_ADMINISTRATIVE
        self.assertEqual(
            self.console.administrative_interaction, CONSOLE_ADMINISTRATIVE
        )

    async def test_ask_errors_are_nonfatal_and_session_remains_usable(self):
        self.assertEqual(
            await self.console.execute_async("ask"), ("Usage: ask <message>.", False)
        )
        for error in (
            RuntimeError("No cognition backend is configured"),
            CognitionError("provider unavailable"),
        ):
            async def fail(_message, *, interaction=None, error=error):
                raise error

            self.app.request_cognition = fail  # type: ignore[method-assign]
            report, stop = await self.console.execute_async("ask hello")
            self.assertIn(str(error), report)
            self.assertFalse(stop)
            self.assertIn("Platform", self.console.execute("platform")[0])

    def test_ask_requires_async_session(self):
        report, stop = self.console.execute("ask What's happening?")
        self.assertIn("active asynchronous console session", report)
        self.assertFalse(stop)

    def test_voice_requires_async_session(self):
        self.assertEqual(
            self.console.execute("voice"),
            ("This command requires an active asynchronous console session.", False),
        )

    def test_due_pending_followup_retains_its_report_details(self):
        self.app.temporal_followup_status = lambda: SimpleNamespace(
            state="due_pending",
            delay_seconds=30,
            remaining_seconds=0,
            purpose="check the room",
        )
        self.assertEqual(
            self.console.execute("followup"),
            (
                "Temporal follow-up\n"
                "  state:         due_pending\n"
                "  delay_seconds: 30\n"
                "  remaining_s:   0\n"
                "  purpose:       check the room",
                False,
            ),
        )

    def test_camera_status_without_configured_camera(self):
        self.assertEqual(
            self.console.execute("camera status"),
            ("Camera\n  state:         unavailable", False),
        )

    async def test_camera_status_and_capture_use_application_api(self):
        camera = FakeCamera()
        app = RobotApplication(
            RobotProfile("camera", "Camera Robot"),
            VirtualHardwareBackend(),
            platform_provider=CountingProvider([self.first, self.first]),
            camera_backend=camera,
        )
        await app.start()
        console = RuntimeConsole(app)
        state_before = app.runtime_state
        published = []
        original_publish = app.events.publish

        async def record(event):
            published.append(event)
            await original_publish(event)

        app.events.publish = record
        self.assertEqual(
            console.execute("camera status"),
            (
                "Camera\n"
                "  backend:       fake-camera\n"
                "  physical:      true\n"
                "  running:       true",
                False,
            ),
        )

        calls = 0
        capture = app.capture_camera_frame

        def recording_capture():
            nonlocal calls
            calls += 1
            return capture()

        app.capture_camera_frame = recording_capture  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "console.jpg"
            report, stop = await console.execute_async(f"camera capture {output}")
            self.assertEqual(output.read_bytes(), JPEG)
        self.assertFalse(stop)
        self.assertEqual(calls, 1)
        self.assertEqual(camera.captures, 1)
        self.assertIn("backend:       fake-camera", report)
        self.assertIn("width:         640", report)
        self.assertIn("height:        480", report)
        self.assertIn("media_type:    image/jpeg", report)
        self.assertIn(f"bytes:         {len(JPEG)}", report)
        self.assertIn(f"output:        {output}", report)
        self.assertIn("status:        ok", report)
        self.assertIs(app.runtime_state, state_before)
        self.assertEqual(published, [])
        await app.stop()

    async def test_camera_capture_validation_and_errors_keep_session_alive(self):
        for command in ("camera capture", "camera capture one two"):
            report, stop = await self.console.execute_async(command)
            self.assertEqual(report, "Usage: camera capture <output_path>.")
            self.assertFalse(stop)

        report, stop = await self.console.execute_async("camera capture nowhere.jpg")
        self.assertIn("No camera backend is configured", report)
        self.assertFalse(stop)

        camera = FakeCamera()
        app = RobotApplication(
            RobotProfile("camera", "Camera Robot"),
            VirtualHardwareBackend(),
            platform_provider=CountingProvider([self.first, self.first]),
            camera_backend=camera,
        )
        await app.start()
        console = RuntimeConsole(app)
        camera.capture_error = RuntimeError("sensor unavailable")
        report, stop = await console.execute_async("camera capture ignored.jpg")
        self.assertIn("Camera capture failed: sensor unavailable", report)
        self.assertFalse(stop)

        camera.capture_error = None
        with patch.object(Path, "write_bytes", side_effect=OSError("read-only path")):
            report, stop = await console.execute_async("camera capture /bad/output.jpg")
        self.assertIn("Camera capture failed: read-only path", report)
        self.assertFalse(stop)
        await app.stop()

    def test_status_projects_current_state_without_sampling(self):
        calls = self.provider.calls
        report, stop = self.console.execute("status")
        self.assertFalse(stop)
        self.assertIn("profile:       test", report)
        self.assertIn("name:          Test Robot", report)
        self.assertIn("lifecycle:     running", report)
        self.assertIn("hostname:      old-host", report)
        self.assertIn("state_age_s:   1.8", report)
        self.assertIn("uptime:        1d 02:03:04", report)
        self.assertIn("cpu_temp_c:    39.2", report)
        self.assertIn("memory:        260 / 415 MiB available (62.7%)", report)
        self.assertIn("backend:       virtual", report)
        self.assertIn("physical:      false", report)
        self.assertIn("capabilities:  none", report)
        self.assertEqual(self.provider.calls, calls)
        self.assertNotIn("secret words", report)

    def test_all_reports_read_new_authoritative_snapshot_without_sampling(self):
        newer = snapshot(hostname="new-host", cpu_temperature_celsius=41)
        self.app._runtime_state = replace(self.app.runtime_state, platform=newer)
        calls = self.provider.calls
        self.assertIn("new-host", self.console.execute("platform")[0])
        self.assertIn("new-host", self.console.execute("status")[0])
        hardware = self.console.execute("hardware")[0]
        self.assertNotIn("hostname", hardware)
        self.assertEqual(self.provider.calls, calls)

    def test_missing_platform_and_metrics_are_clear(self):
        self.app._runtime_state = replace(self.app.runtime_state, platform=None)
        self.assertEqual(
            self.console.execute("platform")[0],
            "Platform\n  state:         unavailable",
        )
        self.app._runtime_state = replace(self.app.runtime_state, platform=snapshot())
        report = self.console.execute("platform")[0]
        self.assertIn("cpu_temp_c:    unknown", report)
        self.assertIn("memory:        unknown", report)
        self.assertIn("uptime:        unknown", report)

    def test_empty_unknown_and_exit_commands(self):
        self.assertEqual(self.console.execute("  "), ("", False))
        self.assertEqual(self.console.execute("quit"), ("", True))
        self.assertEqual(self.console.execute("exit"), ("", True))
        self.assertEqual(
            self.console.execute("events"),
            ("Unknown command: events. Type 'help' for commands.", False),
        )

    async def test_body_and_presence_commands_use_application_semantic_apis(self):
        orientation_calls = []
        presence_calls = []
        set_orientation = self.app.set_body_orientation
        observe_presence = self.app.observe_presence

        async def recording_orientation(**arguments):
            orientation_calls.append(arguments)
            return await set_orientation(**arguments)

        async def recording_presence(**arguments):
            presence_calls.append(arguments)
            return await observe_presence(**arguments)

        self.app.set_body_orientation = recording_orientation  # type: ignore[method-assign]
        self.app.observe_presence = recording_presence  # type: ignore[method-assign]

        report, stop = await self.console.execute_async("BoDy OrIeNt 30 -10")
        self.assertFalse(stop)
        self.assertIn("yaw_deg:       30.0", report)
        self.assertEqual(
            orientation_calls,
            [{"yaw_degrees": 30.0, "pitch_degrees": -10.0, "source": "console"}],
        )

        report, stop = await self.console.execute_async("simulate presence ON")
        self.assertFalse(stop)
        self.assertIn("status:        present", report)
        self.assertEqual(
            presence_calls,
            [{"present": True, "source": "virtual_scenario"}],
        )
        self.assertIn("yaw_deg:       30.0", self.console.execute("body")[0])
        self.assertIn(
            "source:        virtual_scenario",
            self.console.execute("presence")[0],
        )

    async def test_body_orientation_error_does_not_mutate_state(self):
        previous = self.app.runtime_state.body
        report, stop = await self.console.execute_async("body orient 181 0")
        self.assertFalse(stop)
        self.assertIn("Invalid body orientation", report)
        self.assertIs(self.app.runtime_state.body, previous)

    def test_malformed_quoted_command_is_concise(self):
        report, stop = self.console.execute("body '")
        self.assertFalse(stop)
        self.assertIn("Unable to parse command", report)

    async def test_session_eof_and_quit_terminate(self):
        for lines in ([None], ["", "quit"]):
            terminal = FakeTerminal(lines)
            await run_console_session(self.console, terminal)  # type: ignore[arg-type]
            self.assertIn("Test Robot Runtime Console", terminal.output)
            self.assertNotIn("secret words", terminal.output)

    async def test_monitor_can_update_while_console_waits(self):
        waiting = asyncio.Event()
        release = asyncio.Event()

        class WaitingTerminal(FakeTerminal):
            async def read_line(inner_self, prompt):
                inner_self.write(prompt)
                waiting.set()
                await release.wait()
                return None

        session = asyncio.create_task(
            run_console_session(self.console, WaitingTerminal([]))  # type: ignore[arg-type]
        )
        await waiting.wait()
        newer = snapshot(hostname="updated")
        self.app._replace_platform_state(newer)
        self.assertTrue(self.app._platform_monitor.is_running)
        self.assertIn("updated", self.console.execute("status")[0])
        release.set()
        await session

    async def test_session_cancellation_leaves_no_task(self):
        terminal = FakeTerminal([])

        async def blocked(_prompt):
            await asyncio.Event().wait()

        terminal.read_line = blocked
        task = asyncio.create_task(run_console_session(self.console, terminal))  # type: ignore[arg-type]
        await asyncio.sleep(0)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(task.done())


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    def test_colour_detection_and_explicit_override(self):
        tty = TtyStringIO()
        with patch.dict("os.environ", {}, clear=True):
            self.assertTrue(AsyncLineTerminal(stdout=tty).style.enabled)
            self.assertFalse(AsyncLineTerminal(stdout=tty, no_color=True).style.enabled)
            self.assertFalse(AsyncLineTerminal(stdout=io.StringIO()).style.enabled)
        with patch.dict("os.environ", {"NO_COLOR": ""}):
            self.assertFalse(AsyncLineTerminal(stdout=tty).style.enabled)

    async def test_pipe_eof_is_nonblocking_and_cancellable(self):
        read_fd, write_fd = __import__("os").pipe()
        reader = __import__("os").fdopen(read_fd)
        writer = __import__("os").fdopen(write_fd, "w")
        output = io.StringIO()
        terminal = AsyncLineTerminal(reader, output)
        writer.write("hello\n")
        writer.flush()
        self.assertEqual(await terminal.read_line("test> "), "hello")
        writer.close()
        self.assertIsNone(await terminal.read_line("test> "))
        reader.close()


class ConsoleCliTests(unittest.TestCase):
    def test_console_flag_and_defaults(self):
        defaults = build_parser().parse_args([])
        self.assertFalse(defaults.console)
        self.assertFalse(defaults.diagnostics)
        self.assertTrue(build_parser().parse_args(["--console"]).console)
        self.assertEqual(defaults.cognition, "none")
        self.assertFalse(defaults.initiative)
        self.assertFalse(defaults.initiative_actions)
        self.assertFalse(defaults.initiative_continuation)
        self.assertFalse(defaults.initiative_goal_closure)
        self.assertFalse(defaults.no_color)
        self.assertTrue(build_parser().parse_args(["--no-color"]).no_color)
        self.assertEqual(
            build_parser().parse_args(["--cognition", "openai-responses"]).cognition,
            "openai-responses",
        )
        enabled = build_parser().parse_args([
            "--cognition", "openai-responses", "--initiative",
        ])
        self.assertTrue(enabled.initiative)

    def test_console_disables_only_monitor_heartbeat_logging(self):
        self.assertIsNone(build_platform_monitor_policy(build_parser().parse_args([])))
        policy = build_platform_monitor_policy(
            build_parser().parse_args(["--console"])
        )
        self.assertIsNotNone(policy)
        self.assertIsNone(policy.heartbeat_interval_seconds)
        self.assertEqual(policy.interval_seconds, 5.0)

    def test_console_and_diagnostics_are_exclusive(self):
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["--console", "--diagnostics"])
