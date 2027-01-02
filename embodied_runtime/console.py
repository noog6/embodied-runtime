"""Small local development and control interface for the running application."""

import asyncio
import json
from collections.abc import Callable
from io import StringIO
import math
import logging
from pathlib import Path
import re
import shlex
import sqlite3
import time
from contextlib import nullcontext

from embodied_runtime import workspace_tools
from embodied_runtime.conversation_history.model import TRUNCATION_MARKER
from embodied_runtime.conversation_history.continuity import (
    AuthoredResponse, CURRENT_REQUEST, delivery_attempt, link_work,
)
from embodied_runtime import simulation
from embodied_runtime.simulation.research import research_summary
from embodied_runtime.jobs import assignments, precheck
from embodied_runtime.app import RobotApplication
from embodied_runtime.cognition import CognitionError
from embodied_runtime.platform import PlatformSnapshot
from embodied_runtime.interaction import (
    CONSOLE_ADMINISTRATIVE, CONSOLE_DIALOGUE, ConsoleOperatorMessageChannel,
    InteractionContext, InteractionChannel,
)
from embodied_runtime.jobs import (
    JobRun, JobRunStatus, JobTarget, JobTriggerType, WorkspaceError,
)
from embodied_runtime.jobs.catalog import MAX_ID
from embodied_runtime.jobs.model import ISO_WEEKDAYS
from embodied_runtime.jobs.focus import JobFocusProposal
from embodied_runtime.jobs.procedure import ProcedureProposal, CONTENT_LIMITS
from embodied_runtime.memory import NewMemoryLink, NewMemoryPayload, StoredMemory
from embodied_runtime.console_style import ConsoleStyle
from embodied_runtime.terminal import AsyncLineTerminal, ConsoleTerminalError
from embodied_runtime.run_history import (
    DEFAULT_HISTORY_ROOT, MAX_GREP_QUERY_LENGTH, RunDataUnavailable,
    RunMetadataError, UnsupportedRunSchema, canonical_run_id, discover_run_ids,
    grep_run_log, read_run_record,
)

_JOB_UPDATE_SYNTAX = (
    "job update JOB<n> [--title <text>] [--description <text>] (at least one option required)"
)


def _catalog_id(value: str, prefix: str) -> int | None:
    match = re.fullmatch(fr"(?i:{prefix})([1-9]\d*)", value)
    return int(match.group(1)) if match else None


class RuntimeConsole:
    """Interpret a deliberately small set of local development commands."""

    def __init__(
        self,
        application: RobotApplication,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        history_root: Path = DEFAULT_HISTORY_ROOT,
        process_owning: bool = True,
    ) -> None:
        self._application = application
        self._monotonic = monotonic
        self._history_root = history_root
        self._process_owning = process_owning

    @property
    def prompt(self) -> str:
        return f"{self._application.profile.identifier}> "

    @property
    def heading(self) -> str:
        return f"{self._application.profile.name} Runtime Console"

    @property
    def operator_message_prefix(self) -> str:
        return self._application.profile.name

    @property
    def administrative_interaction(self) -> InteractionContext:
        """Classify local commands that do not enter cognition."""
        return CONSOLE_ADMINISTRATIVE

    def execute(self, command: str) -> tuple[str, bool]:
        if not command.lstrip().lower().startswith('job ') or CURRENT_REQUEST.get() is not None:
            return self._execute(command)
        evidence = self._application.continuity.begin(InteractionChannel.CONSOLE, 'administrative')
        token = CURRENT_REQUEST.set(evidence)
        try:
            report, done = self._execute(command)
            self._application.continuity.prepared(evidence)
            if self._application.conversation_history is not None:
                report += f"\nRequest: {evidence.id}"
            return AuthoredResponse(report, evidence), done
        finally:
            CURRENT_REQUEST.reset(token)

    def _execute(self, command: str) -> tuple[str, bool]:
        """Return report text and whether the session should terminate."""
        raw_parts = command.lstrip().split(maxsplit=1)
        if (raw_parts and raw_parts[0].lower() in {"ask", "voice"}) or (
            command.strip().lower() == "job work"
        ):
            return "This command requires an active asynchronous console session.", False
        try:
            words = shlex.split(command)
        except ValueError as error:
            return f"Unable to parse command: {error}.", False
        if not words:
            return "", False
        vocabulary = [word.lower() for word in words]
        if vocabulary == ["cost", "budget"]:
            return json.dumps(self._application.runtime_budget(), indent=2), False
        if vocabulary[0] == "cost":
            ledger = self._application.observability.ledger
            if ledger is None:
                return "Expenditure ledger unavailable.", False
            return ledger.report(vocabulary[1:], self._application.jobs), False
        if vocabulary in (["quit"], ["exit"]):
            return "", True
        if vocabulary in (["help"], ["?"]):
            return self._help(), False
        if vocabulary == ["status"]:
            return self._status(), False
        if vocabulary == ["platform"]:
            return self._platform(), False
        if vocabulary == ["hardware"]:
            return self._hardware(), False
        if vocabulary == ["body"]:
            return self._body(), False
        if vocabulary == ["camera", "status"]:
            return self._camera(), False
        if vocabulary == ["presence"]:
            return self._presence(), False
        if vocabulary == ["memory"]:
            return self._memory(), False
        if vocabulary == ["jobs"]:
            return self._jobs(), False
        if vocabulary and vocabulary[0] == "findings":
            return self._findings(" ".join(words[1:])), False
        if vocabulary[:2] == ["finding", "show"]:
            return self._finding_show(words), False
        if vocabulary[:2] == ["job", "show"]:
            return self._job_show(words), False
        if vocabulary[:2] == ["job", "runs"]:
            return self._job_runs(words), False
        if vocabulary == ["job", "responses"]:
            return self._job_responses(), False
        if vocabulary[:2] == ["job", "save-response"]:
            return self._job_save_response(words), False
        if vocabulary[:2] == ["job", "files"]:
            return self._job_files(words), False
        if vocabulary[:2] == ["job", "file"]:
            return self._job_file(words), False
        if vocabulary[:2] == ["job", "result"]:
            return self._job_result(words), False
        if vocabulary[:2] == ["job", "latest-result"]:
            return self._job_latest_result(words), False
        if vocabulary[:2] == ["job", "update"]:
            return self._job_update(words, command), False
        if (len(words) > 2 and vocabulary[:2] in (
                ["job", "complete"], ["job", "fail"], ["job", "stop"])
                and _catalog_id(words[2], "RUN") is not None):
            return "This command requires an active asynchronous console session.", False
        if vocabulary and vocabulary[0] == "job":
            return self._job_command(words), False
        if vocabulary and vocabulary[0] == "memory" and vocabulary != ["memory", "clear"]:
            return self._persistent_memory_command(words), False
        if vocabulary == ["goal"]:
            return self._goal(), False
        if vocabulary == ["attention"]:
            return self._attention(), False
        if vocabulary == ["followup"]:
            return self._followup(), False
        if vocabulary and vocabulary[0] == "runs":
            return (self._runs() if len(words) == 1 else "Usage: runs."), False
        if vocabulary and vocabulary[0] == "run":
            return self._run_command(words), False
        if vocabulary == ["followup", "clear"]:
            cleared = self._application.clear_temporal_followup()
            return "Temporal follow-up\n  cleared:       " + str(cleared).lower(), False
        if vocabulary == ["goal", "clear"]:
            cleared = self._application.clear_goal()
            return "Active goal\n  cleared:       " + str(cleared).lower(), False
        if vocabulary == ["memory", "clear"]:
            cleared = self._application.working_memory.clear()
            return "\n".join((
                "Working memory",
                f"  cleared:       {cleared}",
                "  turns:         0",
            )), False
        if (
            vocabulary[:2] == ["body", "orient"]
            or vocabulary[:2] == ["simulate", "presence"]
            or vocabulary[:2] == ["camera", "capture"]
        ):
            return "This command requires an active asynchronous console session.", False
        return f"Unknown command: {words[0]}. Type 'help' for commands.", False

    async def lab_command(self, command: str, origin: str) -> str:
        from . import lab_console
        return await lab_console.execute(self._application.profile.identifier, command, origin)

    async def inventory_command(self, command: str, origin: str) -> str:
        """Only the attached console server supplies the original command identity."""
        from . import inventory_intake
        return await inventory_intake.execute(self._application.profile.identifier, command, origin)

    async def execute_async(self, command: str) -> tuple[str, bool]:
        if not command.lstrip().lower().startswith('job '):
            return await self._execute_async(command)
        evidence = self._application.continuity.begin(InteractionChannel.CONSOLE, 'administrative')
        token = CURRENT_REQUEST.set(evidence)
        try:
            report, done = await self._execute_async(command)
            self._application.continuity.prepared(evidence)
            if self._application.conversation_history is not None:
                report += f"\nRequest: {evidence.id}"
            return AuthoredResponse(report, evidence), done
        finally:
            CURRENT_REQUEST.reset(token)

    async def _execute_async(self, command: str) -> tuple[str, bool]:
        """Execute commands, including semantic operations that must be awaited."""
        parts = command.strip().split(maxsplit=2)
        if [part.lower() for part in parts[:2]] == ["job", "assign"]:
            source = CURRENT_REQUEST.get()
            try:
                return await assignments.assign(
                    self._application, parts[2] if len(parts) == 3 else "", source.id if source else None
                ), False
            except Exception:
                return "Assignment unavailable or invalid. Check jobs for a recorded run.", False
        raw_parts = command.lstrip().split(maxsplit=1)
        if raw_parts and raw_parts[0].lower() == "voice":
            if len(raw_parts) != 1:
                return "Usage: voice.", False
            return await self._application.voice.start(source="console"), False
        if raw_parts and raw_parts[0].lower() == "ask":
            message = raw_parts[1] if len(raw_parts) == 2 else ""
            if not message.strip():
                return "Usage: ask <message>.", False
            try:
                response = await self._application.handle_operator_utterance(
                    message, interaction=CONSOLE_DIALOGUE
                )
            except (CognitionError, RuntimeError, ValueError) as error:
                return f"Cognition request failed: {error}.", False
            report = f"{self._application.profile.name}: {response}"
            return (response.with_text(report) if isinstance(response, AuthoredResponse)
                    else report), False
        try:
            words = shlex.split(command)
        except ValueError as error:
            return f"Unable to parse command: {error}.", False
        lowered = [word.lower() for word in words]
        terminal = {
            "complete": JobRunStatus.COMPLETED,
            "fail": JobRunStatus.FAILED,
            "stop": JobRunStatus.STOPPED,
        }.get(lowered[1] if len(lowered) > 1 and lowered[0] == "job" else "")
        if terminal is not None and len(words) > 2:
            run_id = _catalog_id(words[2], "RUN")
            if run_id is not None:
                action = lowered[1]
                summary = " ".join(words[3:]) or None
                if action == "fail" and summary is None:
                    return self._job_terminal_usage(action), False
                try:
                    binding = await self._application.finish_job_run_by_id(
                        run_id, terminal, summary)
                except (KeyError, RuntimeError, TypeError, ValueError) as error:
                    return f"Unable to {action} Job: {error}.", False
                except Exception:
                    return f"Unable to {action} Job: persistence operation failed.", False
                return f"Job RUN{binding.run.id} {binding.run.status.value}.", False
        if lowered[:2] == ["job", "work"]:
            if len(words) not in (2, 3):
                return "Usage: job work [RUN<n>].", False
            try:
                if len(words) == 2:
                    outcome = await self._application.work_current_job_once()
                else:
                    match = re.fullmatch(r"RUN(\d+)", words[2], re.IGNORECASE)
                    if match is None:
                        return "Usage: job work [RUN<n>].", False
                    outcome = await self._application.work_job_run_once(int(match.group(1)))
            except (CognitionError, RuntimeError, ValueError) as error:
                return f"Unable to work current Job: {error}.", False
            continuation = self._job_continuation_for(
                outcome.job_id, outcome.run_id, outcome.task_id,
            )
            return "\n".join((
                "Job work",
                f"  job:           JOB{outcome.job_id}",
                f"  run:           RUN{outcome.run_id}",
                f"  episode:       E{outcome.episode_id}",
                f"  disposition:   {outcome.disposition.value}",
                f"  action:        {outcome.action or 'none'}",
                f"  action_status: {outcome.action_status or 'none'}",
                f"  summary:       {outcome.summary or 'none'}",
                f"  auto_continuation: {self._job_continuation_state(continuation)}",
                f"  auto_steps:    {self._job_continuation_steps(continuation)}",
                *self._job_procedure_summary(outcome.run_id),
            )), False
        if lowered[:2] == ["camera", "capture"]:
            if len(words) != 3:
                return "Usage: camera capture <output_path>.", False
            try:
                frame = self._application.capture_camera_frame()
                Path(words[2]).write_bytes(frame.data)
            except (RuntimeError, OSError) as error:
                return f"Camera capture failed: {error}.", False
            summary = self._application.camera_summary()
            backend = "unknown" if summary is None else summary.backend
            return "\n".join(
                (
                    "Camera capture",
                    f"  backend:       {backend}",
                    f"  width:         {frame.width}",
                    f"  height:        {frame.height}",
                    f"  media_type:    {frame.media_type}",
                    f"  bytes:         {len(frame.data)}",
                    f"  output:        {words[2]}",
                    "  status:        ok",
                )
            ), False
        if lowered[:2] == ["body", "orient"]:
            if len(words) != 4:
                return "Usage: body orient <yaw> <pitch>.", False
            try:
                yaw, pitch = float(words[2]), float(words[3])
                await self._application.set_body_orientation(
                    yaw_degrees=yaw, pitch_degrees=pitch, source="console"
                )
            except (ValueError, RuntimeError) as error:
                return f"Invalid body orientation: {error}.", False
            return self._body(), False
        if lowered[:2] == ["simulate", "presence"]:
            if len(words) != 3 or lowered[2] not in {"on", "off"}:
                return "Usage: simulate presence <on|off>.", False
            present = lowered[2] == "on"
            previous = self._application.runtime_state.presence
            await self._application.observe_presence(
                present=present, source="virtual_scenario"
            )
            if previous is None or previous.present != present:
                import logging
                logging.getLogger(__name__).info(
                    "[SCENARIO] presence=%s source=virtual_scenario",
                    "present" if present else "absent",
                )
            return self._presence(), False
        return self.execute(command)

    def _help(self) -> str:
        leave = "Stop the console and runtime" if self._process_owning else "Disconnect console; runtime continues"
        return "\n".join(
            (
                "Commands",
                "  status                         Show current runtime overview",
                "  cost budget                    Show today’s runtime allowance and routine work status",
                "  cost [session]                 Show costs today or this session",
                "  cost jobs|models [days]        Group costs over 1-90 days (default today)",
                "  cost job JOB<n>|run RUN<n>     Inspect retained costs for a Job or Run",
                "  cost history <1-90>            Compare daily costs including today",
                "  platform                       Show current host platform state",
                "  hardware                       Show robot hardware backend",
                "  body                           Show current body state",
                "  body orient <yaw> <pitch>      Set semantic body orientation",
                "  camera status                  Show configured camera resource",
                "  camera capture <output_path>   Capture one JPEG to an explicit path",
                "  presence                       Show current presence state",
                "  simulate presence <on|off>     Inject virtual presence",
                *(('  lab help                           Local production inventory when enabled',
                   '  inventory receive N "item" "location"   Authorized synthetic intake (attached console)',
                   '  inventory receipt <request-id>         Check an intake receipt')
                  if self._application.profile.identifier == "cog" and not self._process_owning else ()),
                "  ask <message>                  Send one text cognition request",
                "  voice                          Start one bounded voice session",
                "  memory                         Show working-memory metadata",
                "  jobs                           List all Jobs with their latest Run",
                "  findings [query]               List or search durable Findings",
                "  finding show FIND<n>           Show one Finding and its provenance",
                "  job assign <request>           Authorize one agent-selected report assignment",
                "  job notify JOB<n> completed|power_attention_required|power_recovered|rocker_watch sms once|each <hours 1-168>",
                "  job notices JOB<n>             Inspect finite SMS notices and receipts",
                "  job unnotify N<n>              Cancel one notice without disabling its Job",
                "  job show JOB<n>                Show one Job and its assignment",
                "  job runs JOB<n>                List durable occurrences of one Job",
                "  job responses                  Preview ten recent assistant responses",
                "  job save-response JOB<n> CONV<n> <path>   Create from retained text",
                "  job files JOB<n> [directory]   List one Workspace directory level",
                "  job file JOB<n> <path> [offset] Read bounded Workspace text",
                "  job result RUN<n>              Show one durable JobRun result",
                "  job latest-result JOB<n>       Show latest completed JobRun result",
                "  job add <name> [options]       Add an enabled Job definition",
                f"  {_JOB_UPDATE_SYNTAX}",
                "  job enable|disable JOB<n>      Change Job definition state",
                "  job simulation candidates RUN<n>  Inspect one recorded training comparison",
                "  job simulation budget          Show daily time and cognition usage",
                "  job simulation research JOB<n>  Summarize retained gait research",
                "  job simulation history JOB<n> [RUN<n>]  Show recent experiment attempts",
                "  job simulation campaign        Create, start, pause, resume, stop, status or report",
                "  job simulation campaign preview|delegate|revoke JOB<n> RUN<n> [preview-id]",
                "  job simulation start [--adaptive]  Start one simulation-only motor skills run",
                "  job procedure experiment       Create disabled unscheduled experiment Job",
                "  job procedure show|enable|disable JOB<n>",
                "  job procedure activate|reject JOB<n> PROC<version>",
                "  job procedure snapshot RUN<n>  Inspect retained snapshot and feedback",
                "  job procedure compare JOB<n>   Queue exact active/pending comparison",
                "  job procedure trials JOB<n>    List bounded comparisons",
                "  job procedure trial TRIAL<n> [--details]  Inspect recommendation or full evidence",
                "  job procedure seed JOB<n> --name <text> --purpose <text> --applicability <text> --required-capabilities <text> --steps <text> --verification <text> --stopping-conditions <text> [--source RUN<n>]",
                "  job focus show|enable|disable JOB<n>",
                "  job focus seed JOB<n> RUN<n> --question <text> [--status open|blocked] [--blocker <text>]",
                "  job focus clear JOB<n> --reason <text>",
                "  job focus snapshot RUN<n>      Show fixed occurrence focus context",
                "  job start JOB<n>               Start a JobRun and bounded Task",
                "  job precheck JOB<n> [minutes [--ignore-vision-failures]|off]  Inspect or limit repeat startup reviews",
                "  job schedule JOB<n> [daily HH:MM [--timezone ZONE]]",
                "  job schedule JOB<n> hourly [--minute M] [--timezone ZONE]",
                "  job schedule add JOB<n> daily|weekly|monthly|quarterly|interval|hourly ...",
                "  job schedules JOB<n>           List primary and additional schedules",
                "  job schedule enable|disable|remove SCH<n>",
                "  job unschedule JOB<n>          Remove only the primary schedule",
                "  job work [RUN<n>]              Perform one bounded Job work episode",
                "  job current                    Show current JobRun and Task",
                "  job complete [RUN<n>] [summary] Complete one exact JobRun",
                "  job fail [RUN<n>] <error-summary> Fail one exact JobRun",
                "  job stop [RUN<n>] [summary]    Stop one exact JobRun",
                "  memory clear                   Clear session working memory",
                "  memory persistent              Show persistent-memory state",
                "  memory entity add <entity_type> <canonical_name> Create a durable entity",
                "  memory entity find <name>       Exact entity lookup alias",
                "  memory alias add <ENTn> <alias> Add a durable entity alias",
                "  memory find <name>              Exact entity and memory lookup",
                "  memory add <kind> <summary> [options] Create a durable text memory",
                "  memory show <MEMn>              Show one durable memory",
                "  memory list <ENTn>              List an entity's memories",
                "  goal                           Show current active goal",
                "  goal clear                     Clear current active goal",
                "  attention                      Show initiative attention state",
                "  followup                       Show pending temporal follow-up",
                "  followup clear                 Cancel pending temporal follow-up",
                "  runs                           List recent recorded runs",
                "  run show R<n>                  Show one recorded run",
                "  run grep R<n> <text>           Search one run's runtime log",
                "  help                           Show this help",
                f"  quit                           {leave}",
                f"  exit                           {leave}",
            )
        )

    def _jobs(self) -> str:
        store = self._application.jobs
        if store is None:
            return "Jobs\n  persistence:   disabled"
        jobs = store.list_jobs_with_latest_run()
        if not jobs:
            return "Jobs\n  none"
        rows = [("JOB", "STATE", "LAST RUN", "FINISHED AT (UTC)", "TITLE")]
        for job, run_id, run_status, finished_at in jobs:
            job_label = f"JOB{job.id}"
            state = "enabled" if job.enabled else "disabled"
            run_label = f"RUN{run_id}" if run_id is not None else "-"
            if run_status in (JobRunStatus.PENDING, JobRunStatus.RUNNING):
                run_label += f" ({run_status.value})"
            finish_label = finished_at.strftime("%Y-%m-%d %H:%M:%S") if finished_at is not None else "-"
            rows.append((job_label, state, run_label, finish_label, job.name))
        job_width = max(8, max(len(row[0]) for row in rows))
        run_width = max(len(row[2]) for row in rows)
        row_format = "  {:<{job_width}}  {:<8}  {:<{run_width}}  {:<19}  {}"
        lines = ["Jobs"]
        lines.extend(row_format.format(*row, job_width=job_width, run_width=run_width) for row in rows)
        return "\n".join(lines)

    def _findings(self, query: str) -> str:
        store = self._application.jobs
        if store is None:
            return "Findings\n  persistence:   disabled"
        try:
            findings = (store.search_findings(query, limit=10) if query
                        else store.list_findings(limit=20))
        except ValueError as error:
            return f"Invalid Finding search: {error}."
        lines = ["Findings"]
        if not findings:
            lines.append("  none")
        for finding in findings:
            run = store.get_run(finding.run_id)
            status = "unknown" if run is None else run.status.value
            visible = status == "completed"
            claim = finding.claim if len(finding.claim) <= 100 else finding.claim[:97] + "..."
            lines.append(f"  FIND{finding.id} {finding.topic} {finding.kind.value} "
                         f"JOB{finding.job_id}/RUN{finding.run_id} {status} "
                         f"visible={'yes' if visible else 'no'} "
                         f"{finding.published_at.isoformat()} {claim}")
        return "\n".join(lines)

    def _finding_show(self, words: list[str]) -> str:
        if len(words) != 3 or (finding_id := _catalog_id(words[2], "FIND")) is None:
            return "Usage: finding show FIND<n>."
        store = self._application.jobs
        if store is None:
            return "Findings persistence is disabled."
        finding = store.get_finding(finding_id)
        if finding is None:
            return f"Finding not found: FIND{finding_id}."
        run = store.get_run(finding.run_id)
        status = "unknown" if run is None else run.status.value
        lines = ["Finding", f"  id: FIND{finding.id}", f"  topic: {finding.topic}",
                 f"  kind: {finding.kind.value}", f"  source: JOB{finding.job_id}/RUN{finding.run_id}",
                 f"  task: {finding.task_id}", f"  episode: E{finding.episode_id}",
                 f"  source_run_status: {status}",
                 f"  search_visible: {'yes' if status == 'completed' else 'no'}",
                 f"  published_at: {finding.published_at.isoformat()}",
                 "  content_authority: job_authored_non_authoritative",
                 f"  claim: {finding.claim}", "  evidence_basis:"]
        lines.extend(f"    {item.ordinal}. {item.capability} / {item.evidence_class.value} / {item.status}"
                     for item in finding.evidence_basis)
        lines.append("  authority: historical Job-authored claim; re-check current evidence.")
        return "\n".join(lines)

    def _job_show(self, words: list[str]) -> str:
        if len(words) != 3:
            return "Usage: job show JOB<n>."
        job_id = _catalog_id(words[2], "JOB")
        if job_id is None:
            return "Usage: job show JOB<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        job = store.get_job(job_id)
        if job is None:
            return f"Job not found: JOB{job_id}."
        book = getattr(store, "assignments", None)
        source = book.source(job_id) if book else None
        assignment = () if not source else (
            f"  assignment:    report once RUN{source['run_id']} agent={source['agent']} "
            f"console={source['request_id']}",)
        return "\n".join(("Job", f"  id:            JOB{job.id}", *assignment,
            f"  name:          {job.name}",
            f"  enabled:       {str(job.enabled).lower()}",
            f"  carry_forward: {str(job.carry_forward_enabled).lower()}",
            f"  target:        {'unassigned' if job.target is None else job.target}",
            f"  description:   {job.description or '(none)'}"))

    def _job_runs(self, words: list[str]) -> str:
        if len(words) != 3:
            return "Usage: job runs JOB<n>."
        job_id = _catalog_id(words[2], "JOB")
        if job_id is None:
            return "Usage: job runs JOB<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if store.get_job(job_id) is None:
            return f"Job not found: JOB{job_id}."
        runs = store.list_runs(job_id)
        lines = [f"Job runs for JOB{job_id}"]
        lines.extend(f"  RUN{run.id:<5} {run.status.value:<10} {run.created_at.isoformat()}" for run in runs)
        if not runs:
            lines.append("  none")
        return "\n".join(lines)

    def _workspace_job(self, identity: str) -> tuple[int | None, str | None]:
        job_id = _catalog_id(identity, "JOB")
        if job_id is None:
            return None, "invalid Job identity"
        store = self._application.jobs
        if store is None or self._application.job_workspaces is None:
            return None, "Jobs persistence is disabled."
        if store.get_job(job_id) is None:
            return None, f"Job not found: JOB{job_id}."
        return job_id, None

    def _job_responses(self) -> str:
        history = self._application.conversation_history
        if history is None:
            return "Conversation history is disabled."
        try:
            rows = history.recent_responses()
        except sqlite3.Error:
            return "Conversation history unavailable."
        return "\n".join([
            "Recent retained assistant responses (previews)",
            *(f"CONV{row['id']} {row['completed_at']} {row['channel']} "
              f"{json.dumps(row['preview'])}" for row in rows),
        ])

    def _job_save_response(self, words: list[str]) -> str:
        if (len(words) != 5 or not re.fullmatch(r"CONV[1-9][0-9]{0,18}", words[3])
                or not re.fullmatch(r"JOB[1-9][0-9]{0,18}", words[2])
                or max(int(words[2][3:]), int(words[3][4:])) >= 2**63):
            return "Usage: job save-response JOB<n> CONV<n> <logical-path>."
        job_id, error = self._workspace_job(words[2])
        if error is not None:
            return error
        history = self._application.conversation_history
        if history is None:
            return "Conversation history is disabled."
        try:
            text = history.response_text(int(words[3][4:]))
        except sqlite3.Error:
            return "Conversation history unavailable."
        if not text or text.endswith(TRUNCATION_MARKER):
            return "Cannot save a missing, empty or possibly truncated response."
        assert job_id is not None and self._application.job_workspaces is not None
        try:
            result = self._application.job_workspaces.write(job_id, words[4], "create", text)
        except WorkspaceError as error:
            return f"Unable to confirm response save: {error}."
        return (f"Saved {words[3]} to JOB{job_id}:{result.path} "
                f"({result.size_bytes} bytes, content_version: {result.content_version}).")

    def _job_files(self, words: list[str]) -> str:
        if len(words) not in (3, 4):
            return "Usage: job files JOB<n> [directory]."
        job_id, error = self._workspace_job(words[2])
        if error is not None:
            return error if job_id is None and error.endswith(".") else "Usage: job files JOB<n> [directory]."
        assert job_id is not None and self._application.job_workspaces is not None
        directory = words[3] if len(words) == 4 else ""
        try:
            listing = self._application.job_workspaces.list_entries(job_id, directory)
        except WorkspaceError as workspace_error:
            return f"Unable to list JOB{job_id} Workspace: {workspace_error}."
        lines = [f"Job Workspace files for JOB{job_id}", f"  directory:     {directory or '/'}"]
        usage = workspace_tools.quota(self._application.job_workspaces, job_id)
        lines.append("  whole workspace: " + json.dumps(usage, sort_keys=True))
        for entry in listing.entries:
            size = "-" if entry.size_bytes is None else str(entry.size_bytes)
            version = "-" if entry.content_version is None else entry.content_version
            image = (f"  {entry.media_type} {entry.width}x{entry.height}"
                     if entry.kind == "image" else "")
            lines.append(f"  {entry.kind:<9} {size:>7}  {entry.path}  {version}{image}")
        if not listing.entries:
            lines.append("  empty")
        lines.append(f"  more:          {str(listing.next_cursor is not None).lower()}")
        return "\n".join(lines)

    def _job_file(self, words: list[str]) -> str:
        if len(words) not in (4, 5):
            return "Usage: job file JOB<n> <logical-path> [offset_chars]."
        job_id, error = self._workspace_job(words[2])
        if error is not None:
            return error if error.endswith(".") else "Usage: job file JOB<n> <logical-path> [offset_chars]."
        try:
            offset = int(words[4]) if len(words) == 5 else 0
        except ValueError:
            return "Usage: job file JOB<n> <logical-path> [offset_chars]."
        assert job_id is not None and self._application.job_workspaces is not None
        try:
            result = self._application.job_workspaces.read(job_id, words[3], offset)
        except WorkspaceError as workspace_error:
            return f"Unable to read JOB{job_id} Workspace artifact: {workspace_error}."
        returned_end = result.next_offset_chars
        return "\n".join((
            "Job Workspace file", f"  job:           JOB{job_id}",
            f"  path:          {result.path}", f"  content_version: {result.content_version}",
            f"  bytes:         {result.size_bytes}",
            f"  range:         {result.offset_chars}:{returned_end} of {result.total_chars}",
            f"  truncated:     {str(result.truncated).lower()}",
            f"  next_offset:   {result.next_offset_chars}", "  content:", result.content,
        ))

    def _render_job_result(self, run: JobRun) -> str:
        store = self._application.jobs
        assert store is not None
        job = store.get_job(run.job_id)
        assert job is not None
        summary = (
            run.error_summary
            if run.status is JobRunStatus.FAILED else run.outcome_summary or run.error_summary
        )
        trial = store.get_procedure_trial_run(run.id)
        audit = self._application.last_job_episode(run)
        return "\n".join((
            "Job result", f"  job:           JOB{job.id} ({job.name})",
            f"  run:           RUN{run.id}", f"  status:        {run.status.value}",
            f"  started_at:    {run.started_at.isoformat() if run.started_at else 'none'}",
            f"  finished_at:   {run.finished_at.isoformat() if run.finished_at else 'none'}",
            *((f"  evidence:      {trial.render()}",) if trial is not None else ()),
            f"  execution:     {json.dumps(self._application.job_run_execution(run))}",
            f"  summary:       {summary or 'none'}",
            f"  report:        {run.result_report or 'none'}",
            *((f"  last_continue: {json.dumps(audit)}",) if audit else ()),
        ))

    def _job_result(self, words: list[str]) -> str:
        if (len(words) != 3 or len(words[2]) > 22
                or (run_id := _catalog_id(words[2], "RUN")) is None or run_id > MAX_ID):
            return "Usage: job result RUN<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        run = store.get_run(run_id)
        return f"JobRun not found: RUN{run_id}." if run is None else self._render_job_result(run)

    def _job_latest_result(self, words: list[str]) -> str:
        if len(words) != 3 or (job_id := _catalog_id(words[2], "JOB")) is None:
            return "Usage: job latest-result JOB<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if store.get_job(job_id) is None:
            return f"Job not found: JOB{job_id}."
        run = store.get_latest_completed_run(job_id)
        return (f"No completed result for JOB{job_id}." if run is None
                else self._render_job_result(run))

    def _job_command(self, words: list[str]) -> str:
        action = words[1].lower() if len(words) > 1 else ""
        if action in ("notify", "notices", "unnotify"):
            request = CURRENT_REQUEST.get()
            source = f"console:{request.id}" if request else "console"
            return self._application.job_notices.command(words, source)
        if action == "precheck":
            return self._job_precheck(words)
        if action == "simulation":
            if len(words) >= 3 and words[2].lower() == "campaign":
                if self._application.jobs is None:
                    return "Jobs persistence is disabled."
                try:
                    return json.dumps(self._application.campaign.command(words[3:]), indent=2)
                except (RuntimeError, ValueError) as error:
                    return f"Campaign: {error}"
                except (sqlite3.Error, OSError):
                    return "Campaign storage or simulation model unavailable."
            if len(words) == 3 and words[2].lower() == "budget":
                try:
                    return json.dumps(self._application.simulation_budget(), indent=2)
                except Exception:
                    return "Unable to read simulation budget."
            if len(words) >= 3 and words[2].lower() == "research":
                job_id = _catalog_id(words[3], "JOB") if len(words) == 4 else None
                if job_id is None:
                    return "Usage: job simulation research JOB<n>."
                if self._application.jobs is None:
                    return "Jobs persistence is disabled."
                try:
                    return json.dumps(research_summary(self._application.jobs, job_id), indent=2)
                except (ValueError, RuntimeError, sqlite3.Error, OSError):
                    return "Unable to read simulation research."
            if len(words) >= 3 and words[2].lower() == "candidates":
                run_id = _catalog_id(words[3], "RUN") if len(words) == 4 else None
                if run_id is None:
                    return "Usage: job simulation candidates RUN<n>."
                if self._application.jobs is None:
                    return "Jobs persistence is disabled."
                try:
                    return json.dumps(simulation.candidate_evidence(self._application.jobs, run_id), indent=2)
                except Exception:
                    return "Unable to read candidate evidence."
            if len(words) in (4, 5) and words[2].lower() == "history":
                job_id = _catalog_id(words[3], "JOB")
                run_id = _catalog_id(words[4], "RUN") if len(words) == 5 else None
                if job_id is None or (len(words) == 5 and run_id is None):
                    return "Usage: job simulation history JOB<n> [RUN<n>]."
                if self._application.jobs is None:
                    return "Jobs persistence is disabled."
                try:
                    entries = self._application.jobs.simulation_history(job_id, run_id=run_id)
                except Exception:
                    return "Unable to read simulation history."
                return json.dumps(entries, indent=2)
            adaptive = len(words) == 4 and words[3] == "--adaptive"
            if (len(words) != 3 and not adaptive) or words[2].lower() != "start":
                return "Usage: job simulation start [--adaptive]."
            try:
                binding = self._application.start_simulation(adaptive=adaptive)
            except (RuntimeError, ValueError) as error:
                return f"Unable to start simulation: {error}."
            except Exception:
                return "Unable to start simulation: persistence operation failed."
            return (f"Started JOB{binding.job.id} as RUN{binding.run.id} for simulation only. "
                    f"Use job work RUN{binding.run.id}.")
        if action == "procedure":
            return self._job_procedure(words)
        if action == "focus":
            return self._job_focus(words)
        if action == "add":
            return self._job_add(words)
        if action in ("enable", "disable"):
            return self._job_enable(words, action == "enable")
        if action in ("schedule", "schedules"):
            try:
                if action == "schedules":
                    if len(words) != 3 or not _catalog_id(words[2], "JOB"):
                        return "Usage: job schedules JOB<n>."
                    return self._job_schedule(words)
                if len(words) >= 3 and words[2] in ("add", "enable", "disable", "remove"):
                    return self._additional_schedule(words)
                return self._job_schedule(words)
            except Exception:
                return "Unable to inspect or configure Job schedule: persistence operation failed."
        if action == "unschedule":
            try:
                return self._job_unschedule(words)
            except Exception:
                return "Unable to unschedule Job: persistence operation failed."
        if action in ("trigger", "untrigger"):
            return self._job_trigger(words, remove=action == "untrigger")
        if action == "start":
            if len(words) != 3 or (job_id := _catalog_id(words[2], "JOB")) is None:
                return "Usage: job start JOB<n>."
            try:
                binding = self._application.start_job_run(job_id)
            except (KeyError, RuntimeError, TypeError, ValueError) as error:
                return f"Unable to start Job: {error}."
            except Exception:
                return "Unable to start Job: persistence operation failed."
            return (
                f"Started JOB{binding.job.id} as RUN{binding.run.id} "
                f"with Task {binding.task.id}."
            )
        if action == "current":
            if len(words) != 2:
                return "Usage: job current."
            return self._job_current()
        terminal = {
            "complete": JobRunStatus.COMPLETED,
            "fail": JobRunStatus.FAILED,
            "stop": JobRunStatus.STOPPED,
        }.get(action)
        if terminal is not None:
            if (action == "fail" and len(words) < 3) or (
                action in ("complete", "stop") and len(words) < 2
            ):
                return self._job_terminal_usage(action)
            summary = " ".join(words[2:]) or None
            try:
                binding = self._application.finish_job_run(terminal, summary)
            except (KeyError, RuntimeError, TypeError, ValueError) as error:
                return f"Unable to {action} Job: {error}."
            except Exception:
                return f"Unable to {action} Job: persistence operation failed."
            return f"Job RUN{binding.run.id} {binding.run.status.value}."
        return (
            "Usage: job add|update|enable|disable|start|schedule|unschedule|trigger|untrigger|work|current|complete|fail|stop."
        )

    def _job_precheck(self, words: list[str]) -> str:
        usage = "Usage: job precheck JOB<n> [1-1440 [--ignore-vision-failures]|off]."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if len(words) not in (3, 4, 5) or not re.fullmatch(r"JOB[1-9][0-9]{0,17}", words[2], re.I):
            return usage
        job_id = int(words[2][3:])
        try:
            job = store.get_job(job_id)
            if job is None:
                return f"Job not found: JOB{job_id}."
            if len(words) >= 4:
                arg = words[3].lower()
                if arg != "off" and not re.fullmatch(r"[1-9][0-9]{0,3}", arg):
                    return usage
                ignore = len(words) == 5
                if ignore and (words[4] != "--ignore-vision-failures" or arg == "off"):
                    return usage
                store.set_precheck(job_id, None if arg == "off" else int(arg),
                                   ignore_vision_failures=ignore)
            policy = store.get_precheck(job_id)
        except ValueError as error:
            return str(error)
        except sqlite3.Error:
            return "Startup precheck storage unavailable."
        if policy is None:
            return f"JOB{job_id} runtime_ready precheck off."
        baseline = (f"RUN{policy['baseline_run']} at {policy['baseline_at']}"
                    if policy['baseline_run'] else "none")
        return (f"JOB{job_id} runtime_ready precheck / {policy['minutes']} minutes\n"
                f"  Vision failures: {'ignored' if policy['ignore_vision_failures'] else 'require review'}\n"
                f"  If offered now: {precheck.preview(self._application, job, policy)}\n"
                f"  Last full review: {baseline}\n"
                f"  Last decision: {policy['reason'] or 'pending'} at {policy['checked_at'] or '-'}\n"
                f"  Skipped starts: {policy['skips']}")

    def _job_trigger(self, words: list[str], *, remove: bool) -> str:
        store = self._application.jobs
        usage = f"Usage: job {'untrigger' if remove else 'trigger'} JOB<n>" \
                " [power_attention_required|thermal_warning_raised|" \
                "memory_pressure_raised|runtime_ready]."
        if store is None:
            return "Jobs persistence is disabled."
        if len(words) not in ((4,) if remove else (3, 4)) \
                or (job_id := _catalog_id(words[2], "JOB")) is None:
            return usage
        if store.get_job(job_id) is None:
            return f"Job not found: JOB{job_id}."
        if len(words) == 3:
            triggers = [item for item in store.list_triggers() if item.job_id == job_id]
            return (f"JOB{job_id} has no event triggers." if not triggers else "\n".join(
                ["Job triggers", f"  job: JOB{job_id}"] +
                [f"  {item.event_type.value}: enabled={str(item.enabled).lower()}"
                 for item in triggers]))
        try:
            event_type = JobTriggerType(words[3].lower())
            if remove:
                removed = store.remove_trigger(job_id, event_type)
                if removed:
                    self._application.discard_pending_job_trigger(job_id, event_type)
                return (f"Removed {event_type.value} trigger from JOB{job_id}." if removed
                        else f"JOB{job_id} has no {event_type.value} trigger.")
            store.set_trigger(job_id, event_type)
        except (KeyError, TypeError, ValueError) as error:
            return f"Unable to configure Job trigger: {error}."
        return f"Configured JOB{job_id} trigger {event_type.value}."

    def _additional_schedule(self, words):
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        action = words[2]
        if action != "add":
            if len(words) != 4 or not (sid := _catalog_id(words[3], "SCH")):
                return "Usage: job schedule enable|disable|remove SCH<n>."
            if not store.change_calendar(sid, action):
                return f"Unknown schedule SCH{sid}."
            return f"SCH{sid} {action}d."
        usage = ("Usage: job schedule add JOB<n> daily HH:MM | weekly WEEKDAY HH:MM | "
                 "monthly|quarterly DAY HH:MM | interval DAYS YYYY-MM-DD HH:MM | "
                 "hourly MINUTE [--timezone ZONE] [--expires YYYY-MM-DD].")
        if len(words) < 6 or not (job_id := _catalog_id(words[3], "JOB")):
            return usage
        cadence, args = words[4].lower(), words[5:]
        options = {}
        while len(args) >= 2 and args[-2] in ("--timezone", "--expires"):
            key = args[-2][2:]
            if key in options:
                return usage
            options[key] = args[-1]
            args = args[:-2]
        expected = dict(daily=1, hourly=1, weekly=2, monthly=2, quarterly=2, interval=3)
        if len(args) != expected.get(cadence):
            return usage
        day = minute = anchor = None
        try:
            if cadence == "weekly":
                day = ISO_WEEKDAYS.index(args[0].capitalize()) + 1
            elif cadence == "hourly":
                minute = int(args[0])
            elif cadence != "daily":
                day = int(args[0])
                if cadence == "interval":
                    anchor = args[1]
            schedule = store.add_calendar(
                job_id, cadence, None if cadence == "hourly" else args[-1],
                options.get("timezone", self._application.timezone_name), day=day,
                anchor=anchor, minute=minute, expires=options.get("expires"))
        except (ValueError, TypeError):
            return usage
        return f"Added SCH{schedule.schedule_id} for JOB{job_id} ({cadence}, {schedule.timezone})."

    @staticmethod
    def _calendar_detail(store, job_id):
        return "".join(
            f"\n  SCH{s.schedule_id} {s.cadence} day={s.day} time={s.local_time} "
            f"minute={s.minute} timezone={s.timezone} enabled={s.enabled} "
            f"anchor={s.anchor} expires={s.expires} last={s.last_started_slot}"
            + (f" weekday={s.weekday}" if s.weekday else "")
            for s in store.calendars(job_id))

    def _job_schedule(self, words: list[str]) -> str:
        usage = ("Usage: job schedule JOB<n> [daily HH:MM [--timezone ZONE] | "
                 "hourly [--minute M] [--timezone ZONE]].")
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if len(words) < 3 or (job_id := _catalog_id(words[2], "JOB")) is None:
            return usage
        if store.get_job(job_id) is None:
            return f"Job not found: JOB{job_id}."
        if len(words) == 3:
            schedule = store.get_schedule(job_id)
            extra = self._calendar_detail(store, job_id)
            if schedule is None and extra:
                return f"JOB{job_id} additional schedules:" + extra
            if schedule is None:
                return f"JOB{job_id} has no schedule."
            return "\n".join(("Job schedule", f"  job:               JOB{job_id}",
                f"  enabled:           {str(schedule.enabled).lower()}",
                f"  cadence:           {schedule.cadence}",
                (f"  local_time:        {schedule.local_time}" if schedule.cadence == "daily"
                 else f"  minute:            {schedule.minute}"),
                f"  timezone:          {schedule.timezone}",
                f"  last_started_date: {schedule.last_started_local_date or 'none'}",
                f"  last_started_slot: {schedule.last_started_slot.isoformat() if schedule.last_started_slot else 'none'}")) + extra
        cadence = words[3].lower()
        if cadence == "daily":
            if len(words) not in (5, 7) or (len(words) == 7 and words[5] != "--timezone"):
                return usage
            local_time, minute = words[4], None
            timezone = words[6] if len(words) == 7 else self._application.timezone_name
        elif cadence == "hourly":
            options = words[4:]
            if len(options) % 2:
                return usage
            parsed = {}
            for flag, value in zip(options[::2], options[1::2]):
                if flag not in ("--minute", "--timezone") or flag in parsed:
                    return usage
                parsed[flag] = value
            raw_minute = parsed.get("--minute", "0")
            if re.fullmatch(r"[0-9]+", raw_minute) is None:
                return "Unable to schedule Job: hourly minute must be an integer from 0 through 59."
            try:
                minute = int(raw_minute)
            except ValueError:
                return "Unable to schedule Job: hourly minute must be an integer from 0 through 59."
            local_time = None
            timezone = parsed.get("--timezone", self._application.timezone_name)
        else:
            return usage
        try:
            schedule = store.set_schedule(job_id, local_time, timezone,
                                          cadence=cadence, minute=minute)
        except (KeyError, TypeError, ValueError) as error:
            return f"Unable to schedule Job: {error}."
        except Exception:
            return "Unable to schedule Job: persistence operation failed."
        if schedule.cadence == "hourly":
            return (f"Scheduled JOB{job_id} hourly at minute {schedule.minute} "
                    f"{schedule.timezone}.")
        return (f"Scheduled JOB{job_id} daily at {schedule.local_time} "
                f"{schedule.timezone}.")

    def _job_unschedule(self, words: list[str]) -> str:
        if len(words) != 3 or (job_id := _catalog_id(words[2], "JOB")) is None:
            return "Usage: job unschedule JOB<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if store.get_job(job_id) is None:
            return f"Job not found: JOB{job_id}."
        try:
            extra = self._calendar_detail(store, job_id)
            removed = store.remove_schedule(job_id)
            if extra:
                state = "removed" if removed else "absent"
                return f"JOB{job_id} primary schedule {state}. Additional schedules remain:" + extra
        except Exception:
            return "Unable to unschedule Job: persistence operation failed."
        return f"Unscheduled JOB{job_id}." if removed else f"JOB{job_id} has no schedule."

    @staticmethod
    def _job_terminal_usage(action: str) -> str:
        if action == "fail":
            return "Usage: job fail [RUN<n>] <error-summary>."
        return f"Usage: job {action} [RUN<n>] [summary]."

    def _job_add(self, words: list[str]) -> str:
        if len(words) < 3:
            return "Usage: job add <name> [--description <text>] [--target <kind>:<identifier>]."
        name = words[2]
        description = ""
        target = None
        index = 3
        try:
            while index < len(words):
                option = words[index].lower()
                if option not in ("--description", "--target") or index + 1 >= len(words):
                    raise ValueError("invalid job add options")
                value = words[index + 1]
                if option == "--description":
                    description = value
                else:
                    pieces = value.split(":")
                    if len(pieces) != 2:
                        raise ValueError("target must use <kind>:<identifier>")
                    target = JobTarget(*pieces)
                index += 2
            store = self._application.jobs
            if store is None:
                raise RuntimeError("Jobs persistence is disabled")
            job = store.create_job(name, description, target=target)
            link_work('definition_created', job.id)
        except (KeyError, RuntimeError, TypeError, ValueError):
            return "Unable to add Job: invalid name, description, or target."
        except Exception:
            return "Unable to add Job: persistence operation failed."
        return f"Added JOB{job.id}: {job.name}."

    def _job_enable(self, words: list[str], enabled: bool) -> str:
        action = "enable" if enabled else "disable"
        if len(words) != 3 or (job_id := _catalog_id(words[2], "JOB")) is None:
            return f"Usage: job {action} JOB<n>."
        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        try:
            job = store.set_job_enabled(job_id, enabled)
        except KeyError:
            return f"Job not found: JOB{job_id}."
        except (RuntimeError, TypeError, ValueError):
            return f"Unable to {action} JOB{job_id}."
        except Exception:
            return f"Unable to {action} JOB{job_id}: persistence operation failed."
        if not enabled:
            self._application.discard_pending_job_activations(job_id)
        return f"JOB{job.id} {'enabled' if enabled else 'disabled'}."

    def _job_procedure_summary(self, run_id: int) -> list[str]:
        from embodied_runtime.jobs.trial import render_trial_request
        store = self._application.jobs
        evidence = store.get_run_procedure(run_id) if store else None
        snapshot = evidence['snapshot'] if evidence else None
        captured = f"PROC{snapshot['version']}" if snapshot else 'none' if evidence else 'not recorded'
        supplied = str(evidence['supplied']).lower() if evidence else 'not recorded'
        lines = [f'  procedure:     captured {captured}; supplied={supplied}',
                 f'  trial request: {render_trial_request(evidence)}']
        if evidence and evidence['feedback']:
            lines.append('  procedure feedback (model): ' + json.dumps(evidence['feedback'], ensure_ascii=True))
        if evidence and evidence['candidate_disposition']:
            lines.append(f"  procedure candidate: {evidence['candidate_disposition']}")
        return lines

    def _job_procedure(self, words: list[str]) -> str:
        usage = ('Usage: job procedure experiment; job procedure show|enable|disable JOB<n>; '
                 'job procedure activate|reject JOB<n> PROC<version>; '
                 'job procedure snapshot RUN<n>; job procedure compare JOB<n>; job procedure trials JOB<n>; '
                 'job procedure trial TRIAL<n> [--details]; job procedure seed JOB<n> '
                 '--name <text> --purpose <text> --applicability <text> '
                 '--required-capabilities <text> --steps <text> --verification <text> '
                 '--stopping-conditions <text> [--source RUN<n>].')
        app = self._application
        store = app.jobs
        if store is None:
            return 'Jobs persistence is disabled.'
        if len(words) < 3:
            return usage
        action = words[2].lower()
        try:
            if action == 'experiment' and len(words) == 3:
                job = store.create_procedure_experiment()
                link_work('definition_created', job.id)
                return (f'Created JOB{job.id}: {job.name}; persisted; disabled, unscheduled; '
                        'procedure policy enabled for this exact new Job. No Run started.')
            if len(words) < 4:
                return usage
            if action == 'trial' and (len(words) == 4 or len(words) == 5 and words[4] == '--details'):
                trial_id = _catalog_id(words[3], 'TRIAL')
                trial = store.get_procedure_trial(trial_id) if trial_id else None
                if trial is None:
                    return 'Trial not found.'
                from embodied_runtime.jobs.trial import render_comparison
                attempts = store.procedure_trial_attempts(trial_id)
                return render_comparison(trial, attempts, current=store.procedure_trial_current(trial),
                    eligible=store.procedure_trial_activation_eligible(trial), details=len(words) == 5)
            if action == 'trials' and len(words) == 4:
                job_id = _catalog_id(words[3], 'JOB')
                if job_id is None:
                    return usage
                trials = store.list_procedure_trials(job_id)
                from embodied_runtime.jobs.trial import trial_progress
                return '\n'.join(f'TRIAL{t["id"]} JOB{job_id} {t["state"]} '
                                 f'PROC{t["active"]["version"]} vs PROC{t["pending"]["version"]}; '
                                 f'{trial_progress(t, store.procedure_trial_attempts(t["id"]))}' for t in trials) or 'No trials.'
            if action == 'snapshot':
                run_id = _catalog_id(words[3], 'RUN')
                if len(words) != 4 or run_id is None:
                    return usage
                run = store.get_run(run_id)
                if run is None:
                    return f'Run not found: RUN{run_id}.'
                evidence = store.get_run_procedure(run_id)
                if evidence is None:
                    return '\n'.join(('No retained procedure evidence: not opted in or outside the retention window.',
                                      *self._job_procedure_summary(run_id)))
                job = store.get_job(run.job_id)
                applicable = (job is not None and job.procedure_enabled and
                              evidence['definition_identity'] == store.focus_definition_identity(job.id))
                return '\n'.join((f'RUN{run_id} JOB{run.job_id} independently accepted status={run.status.value}',
                    *self._job_procedure_summary(run_id),
                    f'Guidance currently permitted={str(applicable).lower()}; captured version is immutable.',
                    'supplied records runtime projection; feedback is a cognition report, not verified use or effectiveness.',
                    json.dumps(evidence, ensure_ascii=True, sort_keys=True)))
            job_id = _catalog_id(words[3], 'JOB')
            if job_id is None or action not in ('show', 'enable', 'disable', 'seed', 'activate', 'reject', 'compare'):
                return usage
            job = store.get_job(job_id)
            if job is None:
                return f'Job not found: JOB{job_id}.'
            if action == 'compare' and len(words) == 4:
                decision = app.queue_procedure_comparison(job_id)
                disposition = decision['disposition'].replace('_', ' ')
                return (f'JOB{job_id} incumbent PROC{decision["active_version"]}; '
                        f'candidate PROC{decision["pending_version"]}: {disposition} as TRIAL{decision["trial_id"]}; '
                        'operator requested; persisted.')
            if action == 'show' and len(words) == 4:
                active, pending = store.get_procedure(job_id, 'active'), store.get_procedure(job_id, 'pending')
                return '\n'.join((f'JOB{job_id} procedure enabled={str(job.procedure_enabled).lower()}',
                    f'Active: {"PROC" + str(active["version"]) if active else "none"}; pending: {"PROC" + str(pending["version"]) if pending else "none"}',
                    f'Active compatible={str(active is not None and active["definition_identity"] == store.focus_definition_identity(job_id)).lower()}',
                    'Operator review is a runtime fact, not proof of current-world truth or effectiveness.',
                    json.dumps(dict(active=active, pending=pending), ensure_ascii=True, sort_keys=True)))
            # Disablement is an immediate kill switch, including live/parked work.
            if action == 'disable' and len(words) == 4:
                store.set_procedure_enabled(job_id, False)
                return f'JOB{job_id} procedure disabled; persisted; live guidance withheld.'
            if any(c.job_id == job_id for c in app.job_execution_contexts):
                return f'Unable to change JOB{job_id} procedure: its current JobRun is still active.'
            if action == 'enable' and len(words) == 4:
                store.set_procedure_enabled(job_id, True)
                return f'JOB{job_id} procedure enabled; persisted.'
            if action in ('activate', 'reject'):
                version = _catalog_id(words[4], 'PROC') if len(words) == 5 else None
                if version is None:
                    return usage
                store.review_procedure(job_id, version, activate=action == 'activate')
                return f'JOB{job_id} PROC{version} {"activated" if action == "activate" else "rejected"}; persisted.'
            if action == 'seed':
                if len(words[4:]) % 2:
                    return usage
                options = {}
                for index in range(4, len(words), 2):
                    key = words[index].removeprefix('--').replace('-', '_')
                    if not words[index].startswith('--') or key not in (*CONTENT_LIMITS, 'source') or key in options:
                        return usage
                    options[key] = words[index + 1]
                source_text = options.pop('source', None)
                source_id = _catalog_id(source_text, 'RUN') if source_text else None
                if source_text is not None and source_id is None:
                    return usage
                proposal = ProcedureProposal.parse({**options, 'basis': None})
                disposition = store.seed_procedure(job_id, proposal, source_id)
                pending = store.get_procedure(job_id, 'pending')
                return (f'JOB{job_id} candidate disposition={disposition}; pending PROC{pending["version"]}; '
                        'persisted; operator-authored seed requires explicit activation.')
            return usage
        except (KeyError, TypeError, ValueError) as error:
            return f'Unable to administer procedure: {error}.'
        except Exception:
            return 'Unable to administer procedure: persistence operation failed.'

    def _job_focus(self, words: list[str]) -> str:
        usage = ("Usage: job focus show|enable|disable JOB<n>; "
                 "job focus seed JOB<n> RUN<n> --question <text> [--status open|blocked] [--blocker <text>]; "
                 "job focus clear JOB<n> --reason <text>; job focus snapshot RUN<n>.")
        if len(words) < 4:
            return usage
        action = words[2].lower()
        app = self._application
        store = app.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if action == "snapshot":
            try:
                run_id = _catalog_id(words[3], "RUN")
                if len(words) != 4 or run_id is None:
                    return usage
                context = next((c for c in app.job_execution_contexts if c.run_id == run_id), None)
                if context is None:
                    return "No live occurrence snapshot for that Run."
                job = store.get_job(context.job_id)
                if (job is None or not context.focus_enabled or context.focus_definition !=
                        store.focus_definition_identity(context.job_id)
                        or not job.carry_forward_enabled):
                    return "Carry-forward focus withheld: disabled or Job definition changed."
                return context.focus_section or "No applicable focus in this occurrence snapshot."
            except Exception:
                return "Unable to inspect focus snapshot: persistence operation failed."
        job_id = _catalog_id(words[3], "JOB")
        if job_id is None or action not in ("show", "enable", "disable", "seed", "clear"):
            return usage
        try:
            job = store.get_job(job_id)
            if job is None:
                return f"Job not found: JOB{job_id}."
            if action == "show":
                if len(words) != 4:
                    return usage
                focus = store.get_focus(job_id)
                lines = [f"JOB{job_id} carry-forward enabled={str(job.carry_forward_enabled).lower()}"]
                if focus is None:
                    return "\n".join((*lines, "Current focus: none"))
                applicable = (job.carry_forward_enabled and focus.definition_identity ==
                              store.focus_definition_identity(job_id))
                lines.extend((f"  applicable: {str(applicable).lower()}",
                              f"  definition_identity: {focus.definition_identity}",
                              f"  updated_at: {focus.updated_at.isoformat()}",
                              focus.render(app._aware_wall_clock())))
                return "\n".join(lines)
            if any(c.job_id == job_id for c in app.job_execution_contexts):
                return f"Unable to change JOB{job_id} focus: its current JobRun is still active."
            if action in ("enable", "disable"):
                if len(words) != 4:
                    return usage
                job = store.set_carry_forward_enabled(job_id, action == "enable")
                return f"JOB{job.id} carry-forward {action}d; persisted."
            if action == "clear":
                if len(words) != 6 or words[4] != "--reason":
                    return usage
                proposal = JobFocusProposal("clear", reason=words[5])
                source_id = None
            else:
                source_id = _catalog_id(words[4], "RUN") if len(words) > 4 else None
                if source_id is None or len(words) < 7 or len(words[5:]) % 2:
                    return usage
                options = {}
                for index in range(5, len(words), 2):
                    key = words[index]
                    if key not in ("--question", "--status", "--blocker") or key in options:
                        return usage
                    options[key] = words[index + 1]
                proposal = JobFocusProposal("set", options.get("--question"),
                                            options.get("--status", "open"), options.get("--blocker"))
            focus = store.administer_focus(job_id, proposal, source_id)
            logging.getLogger(__name__).info(
                "[JOBS] job=JOB%s focus=%s source_run=%s status=%s version=%s question_chars=%s blocker_chars=%s",
                job_id, action, focus.source_run_id if focus else 0,
                focus.status if focus else "none", focus.version if focus else 0,
                len(focus.question) if focus else 0, len(focus.blocker or "") if focus else 0)
            return (f"JOB{job_id} focus persisted; version={focus.version} author=operator source=RUN{focus.source_run_id}."
                    if focus else f"JOB{job_id} focus cleared; persisted.")
        except (KeyError, TypeError, ValueError) as error:
            return f"Unable to change focus: {error}."
        except Exception:
            return "Unable to administer focus: persistence operation failed."

    def _job_update(self, words: list[str], command: str) -> str:
        usage = f"Usage: {_JOB_UPDATE_SYNTAX}."
        if len(words) < 4 or (job_id := _catalog_id(words[2], "JOB")) is None:
            return usage

        # Keep the original value spelling so quoted flag-like text remains valid.
        source = StringIO(command)
        lexer = shlex.shlex(source, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        for _ in range(3):
            lexer.get_token()
        fields = {"--title": "name", "--description": "description"}
        changes = {}
        for option in lexer:
            field = fields.get(option)
            if field is None or field in changes:
                return usage
            start = source.tell()
            value = lexer.get_token()
            raw_value = command[start:source.tell()].lstrip(lexer.whitespace)
            if value is None or raw_value.startswith("--"):
                return usage
            changes[field] = value

        store = self._application.jobs
        if store is None:
            return "Jobs persistence is disabled."
        if any(c.job_id == job_id for c in self._application.job_execution_contexts):
            return f"Unable to update JOB{job_id}: its current JobRun is still active."
        try:
            job = store.update_job_definition(job_id, **changes)
        except KeyError:
            return f"Job not found: JOB{job_id}."
        except (RuntimeError, TypeError, ValueError) as error:
            return f"Unable to update JOB{job_id}: {error}."
        except Exception:
            return f"Unable to update JOB{job_id}: persistence operation failed."
        if len(changes) == 2:
            return f"Updated JOB{job.id} title and description."
        field = "title" if "name" in changes else "description"
        return f"Updated JOB{job.id} {field}."

    def _job_current(self) -> str:
        binding = self._application.current_job_run
        if binding is None:
            return "Current Job\n  none"
        continuation = self._job_continuation_for(
            binding.job.id, binding.run.id, binding.task.id,
        )
        target = "unassigned" if binding.job.target is None else str(binding.job.target)
        return "\n".join((
            "Current Job",
            f"  job:           JOB{binding.job.id}",
            f"  run:           RUN{binding.run.id}",
            f"  name:          {binding.job.name}",
            f"  target:        {target}",
            f"  run_status:    {binding.run.status.value}",
            f"  task_id:       {binding.task.id}",
            f"  task_status:   {binding.task.status.value}",
            f"  progress:      {self._job_progress()}",
            f"  readiness:     {self._job_continuation_readiness(continuation)}",
            *self._job_continuation_delay_lines(continuation),
            *self._job_continuation_event_lines(continuation),
            f"  auto_continuation:    {self._job_continuation_state(continuation)}",
            f"  auto_steps_remaining: {self._job_continuation_steps(continuation)}",
        ))

    def _job_progress(self) -> str:
        progress = self._application.job_progress
        if progress is None or not progress.counters:
            return "none"
        return ", ".join(
            f"{counter.name}={counter.value}" for counter in progress.counters
        )

    def _job_continuation_for(self, job_id, run_id, task_id):
        """Return continuation diagnostics only for one exact occurrence."""
        continuation = self._application.job_continuation
        if (continuation is None
                or (continuation.job_id, continuation.run_id, continuation.task_id)
                != (job_id, run_id, task_id)):
            return None
        return continuation

    @staticmethod
    def _job_continuation_state(continuation) -> str:
        return "none" if continuation is None else continuation.state.value

    @staticmethod
    def _job_continuation_steps(continuation) -> str:
        return "0" if continuation is None else str(
            continuation.automatic_steps_remaining
        )

    @staticmethod
    def _job_continuation_readiness(continuation) -> str:
        return "none" if continuation is None else continuation.readiness.value

    def _job_continuation_delay_lines(self, continuation) -> tuple[str, ...]:
        if continuation is None:
            return ()
        remaining = self._application.job_continuation_delay_remaining()
        if remaining is None:
            return ()
        return (f"  delay_remaining: {remaining}s",)

    @staticmethod
    def _job_continuation_event_lines(continuation) -> tuple[str, ...]:
        if (continuation is None
                or continuation.readiness.value != "wait_for_event"
                or continuation.event_type is None):
            return ()
        return (
            f"  waiting_event: {continuation.event_type.value}",
            f"  event_satisfied: {str(continuation.event_satisfied).lower()}",
        )

    def _runs(self) -> str:
        run_ids, older = discover_run_ids(self._history_root)
        lines = ["Run history"]
        if not run_ids:
            lines.append("  none")
        for run_id in run_ids:
            try:
                record = read_run_record(self._history_root, run_id)
            except (OSError, RunMetadataError):
                lines.append(f"  {run_id}   unavailable")
            else:
                lines.append(
                    f"  {run_id}   {record.status:<12} {record.started_at}  {record.duration}"
                )
        if older:
            lines.append(f"  {older} older runs not shown")
        return "\n".join(lines)

    def _run_command(self, words: list[str]) -> str:
        action = words[1].lower() if len(words) > 1 else ""
        usage = ("Usage: run show R<n>." if action == "show"
                 else "Usage: run grep R<n> <text>.")
        if action == "show" and len(words) == 3:
            run_id = canonical_run_id(words[2])
            if run_id is None:
                return usage
            try:
                record = read_run_record(self._history_root, run_id)
            except FileNotFoundError:
                return f"Run {run_id} not found."
            except UnsupportedRunSchema as error:
                return f"Run {run_id} uses unsupported schema version {error.version}."
            except RunDataUnavailable:
                return f"Run {run_id} metadata unavailable."
            except RunMetadataError:
                return f"Run {run_id} metadata is invalid."
            value = lambda item: "none" if item is None else str(item)
            return "\n".join((
                f"Run {run_id}",
                f"  schema:        {record.schema_version}",
                f"  status:        {record.status}",
                f"  exit_code:     {value(record.exit_code)}",
                f"  started_at:    {record.started_at}",
                f"  ended_at:      {value(record.ended_at)}",
                f"  duration:      {record.duration}",
                f"  profile:       {record.profile}",
                f"  hardware:      {record.hardware}",
                f"  config_source: {value(record.config_source)}",
            ))
        if action == "grep" and len(words) >= 4:
            run_id = canonical_run_id(words[2])
            query = " ".join(words[3:])
            if run_id is None or not query or len(query) > MAX_GREP_QUERY_LENGTH:
                return usage
            try:
                matches, truncated = grep_run_log(self._history_root, run_id, query)
            except FileNotFoundError:
                return f"Run {run_id} not found."
            except RunDataUnavailable:
                return f"Run {run_id} runtime log unavailable."
            lines = [f"Matches in {run_id} for {query!r}"]
            lines.extend(f"  {number}: {line}" for number, line in matches)
            if not matches:
                lines.append("  none")
            if truncated:
                lines.append("  more matches not shown")
            return "\n".join(lines)
        return usage

    def _memory(self) -> str:
        memory = self._application.working_memory
        return "\n".join((
            "Working memory",
            f"  turns:         {len(memory)}",
            f"  capacity:      {memory.capacity}",
            f"  text_limit:    {memory.text_limit}",
        ))

    def _persistent_memory_command(self, words: list[str]) -> str:
        store = self._application.persistent_memory
        if len(words) == 2 and words[1].lower() == "persistent":
            return "Persistent memory\n  state:         " + (
                "unconfigured" if store is None else "ready\n  backend:       sqlite"
            )
        if store is None:
            return "Persistent memory is unconfigured."
        command = [word.lower() for word in words]
        try:
            if command[:3] == ["memory", "entity", "add"]:
                if len(words) != 5:
                    return "Usage: memory entity add <entity_type> <canonical_name>."
                entity = store.create_entity(words[3], words[4])
                return "\n".join(("Created entity", f"  id:            {entity.identity}",
                                  f"  type:          {entity.entity_type}",
                                  f"  name:          {entity.canonical_name}"))
            if command[:3] == ["memory", "entity", "find"]:
                if len(words) != 4:
                    return "Usage: memory entity find <name>."
                return self._find_persistent(words[3])
            if command[:3] == ["memory", "alias", "add"]:
                if len(words) != 5:
                    return "Usage: memory alias add <ENTn> <alias>."
                entity_id = self._identity(words[3], "ENT")
                alias = store.add_entity_alias(entity_id, words[4])
                return "\n".join(("Added entity alias", f"  entity:        ENT{alias.entity_id}",
                                  f"  alias:         {alias.alias}"))
            if command[:2] == ["memory", "find"]:
                if len(words) != 3:
                    return "Usage: memory find <name>."
                return self._find_persistent(words[2])
            if command[:2] == ["memory", "show"]:
                if len(words) != 3:
                    return "Usage: memory show <MEMn>."
                item = store.get_memory(self._identity(words[2], "MEM"))
                return "Persistent memory not found." if item is None else self._format_memory(item, True)
            if command[:2] == ["memory", "list"]:
                if len(words) != 3:
                    return "Usage: memory list <ENTn>."
                entity_id = self._identity(words[2], "ENT")
                if store.get_entity(entity_id) is None:
                    return f"Persistent-memory entity ENT{entity_id} not found."
                memories = store.list_memories_for_entity(entity_id)
                lines = [f"Memories for ENT{entity_id}"]
                lines.extend(self._format_memory(item, False) for item in memories)
                if not memories:
                    lines.append("  none")
                return "\n".join(lines)
            if command[:2] == ["memory", "add"]:
                return self._add_persistent_memory(words)
        except (ValueError, TypeError, RuntimeError) as error:
            return f"Persistent-memory command failed: {error}."
        return "Unknown persistent-memory command. Type 'help' for commands."

    @staticmethod
    def _identity(value: str, prefix: str) -> int:
        match = re.fullmatch(prefix + r"([1-9]\d*)", value, re.IGNORECASE)
        if match is None:
            raise ValueError(f"invalid {prefix} identity: {value}")
        return int(match.group(1))

    def _find_persistent(self, name: str) -> str:
        store = self._application.persistent_memory
        assert store is not None
        entities = store.find_entities_exact(name)
        if not entities:
            return "No exact persistent-memory entity match."
        groups = []
        for entity in entities:
            lines = [entity.identity, f"  type:          {entity.entity_type}",
                     f"  name:          {entity.canonical_name}"]
            for item in store.list_memories_for_entity(entity.id):
                lines.extend((f"  {item.record.identity} {item.record.kind}",
                              f"    {item.record.summary}"))
            groups.append("\n".join(lines))
        return "\n\n".join(groups)

    def _add_persistent_memory(self, words: list[str]) -> str:
        if len(words) < 4 or not words[2] or not words[3]:
            return "Usage: memory add <kind> <summary> [options]."
        values = {"predicate": None, "value": None, "source-kind": None,
                  "source-label": None, "confidence": None}
        links = []
        index = 4
        while index < len(words):
            option = words[index]
            if option not in {"--link", "--predicate", "--value", "--source-kind",
                              "--source-label", "--confidence"} or index + 1 >= len(words):
                raise ValueError(f"invalid or incomplete memory option: {option}")
            value = words[index + 1]
            if option == "--link":
                identity, separator, role = value.partition(":")
                if not separator or not role:
                    raise ValueError(f"invalid entity link: {value}")
                links.append(NewMemoryLink(self._identity(identity, "ENT"), role))
            else:
                values[option[2:]] = value
            index += 2
        confidence = None if values["confidence"] is None else float(values["confidence"])
        store = self._application.persistent_memory
        assert store is not None
        item = store.create_memory(
            words[2], words[3], links=links,
            payloads=(NewMemoryPayload("text", "text/plain", inline_text=words[3]),),
            predicate=values["predicate"], value_text=values["value"],
            source_kind=values["source-kind"], source_label=values["source-label"],
            confidence=confidence,
        )
        return "Created memory\n" + self._format_memory(item, True)

    @staticmethod
    def _format_memory(item: StoredMemory, detailed: bool) -> str:
        record = item.record
        if not detailed:
            return f"  {record.identity} {record.kind}\n    {record.summary}"
        lines = [record.identity, f"  kind:          {record.kind}",
                 f"  status:        {record.status}", f"  summary:       {record.summary}"]
        for label, value in (("predicate", record.predicate), ("value", record.value_text),
                             ("source_kind", record.source_kind),
                             ("source_label", record.source_label),
                             ("confidence", record.confidence), ("created_at", record.created_at.isoformat())):
            if value is not None:
                lines.append(f"  {label + ':':15} {value}")
        lines.append("Links")
        lines.extend(f"  ENT{link.entity_id}  {link.role}" for link in item.links)
        lines.append("Payloads")
        for payload in item.payloads:
            lines.extend((f"  id:            {payload.id}",
                          f"  kind:          {payload.payload_kind}",
                          f"  media_type:    {payload.media_type}",
                          f"  text:          {payload.inline_text}"))
        return "\n".join(lines)

    def _goal(self) -> str:
        goal = self._application.active_goal
        lines = [
            "Active goal",
            f"  state:         {'none' if goal is None else 'active'}",
        ]
        if goal is not None:
            lines.append(f"  id:            G{goal.id}")
            lines.append(f"  description:   {goal.description}")
        return "\n".join(lines)

    def _attention(self) -> str:
        status = self._application.attention.status()
        autonomous_episodes = self._application.episode_coordinator.current_autonomous_episodes
        lines = [
            "Attention",
            f"  autonomous_enabled: {str(status.enabled).lower()}",
            f"  autonomous_state: {status.state}",
            "",
            "Operator lane",
            f"  id:            {'none' if status.operator_episode_id is None else f'E{status.operator_episode_id}'}",
            f"  state:         {status.operator_episode_state or 'none'}",
            f"  trigger:       {status.operator_episode_trigger or 'none'}",
            f"  source:        {status.operator_episode_source or 'none'}",
            f"  concern:       {status.operator_episode_concern or 'none'}",
            f"  goal_id:       {'none' if status.operator_episode_goal_id is None else f'G{status.operator_episode_goal_id}'}",
            "",
            "Autonomous lane",
            f"  id:            {'none' if status.autonomous_episode_id is None else f'E{status.autonomous_episode_id}'}",
            f"  state:         {status.autonomous_episode_state or 'none'}",
            f"  trigger:       {status.autonomous_episode_trigger or 'none'}",
            f"  source:        {status.autonomous_episode_source or 'none'}",
            f"  concern:       {status.autonomous_episode_concern or 'none'}",
            f"  goal_id:       {'none' if status.autonomous_episode_goal_id is None else f'G{status.autonomous_episode_goal_id}'}",
            "",
            "Autonomous episodes",
            *(f"  E{episode.id}:        {episode.trigger_source}"
              for episode in autonomous_episodes),
            "",
            "Last episode",
            f"  id:            {'none' if status.last_episode_id is None else f'E{status.last_episode_id}'}",
            f"  state:         {status.last_episode_state or 'none'}",
            f"  trigger:       {status.last_episode_trigger or 'none'}",
            f"  source:        {status.last_episode_source or 'none'}",
            f"  concern:       {status.last_episode_concern or 'none'}",
            f"  goal_id:       {'none' if status.last_episode_goal_id is None else f'G{status.last_episode_goal_id}'}",
            f"  completion_reason: {status.last_episode_completion_reason or 'none'}",
            "",
            "Last autonomous initiative",
            f"  last_trigger:  {status.last_trigger or 'none'}",
            f"  last_source:   {status.last_source or 'none'}",
            f"  last_action:   {status.last_action or 'none'}",
            f"  last_action_status: {status.last_action_status or 'none'}",
            f"  last_response: {status.last_response or 'unavailable'}",
            f"  last_inspection_state: {status.last_inspection_state}",
            f"  last_inspection_area: {status.last_inspection_area or 'none'}",
            f"  last_inspection_status: {status.last_inspection_status or 'none'}",
            f"  last_visual_state: {status.last_visual_state}",
            f"  last_visual_focus: {status.last_visual_focus or 'none'}",
            f"  last_visual_status: {status.last_visual_status or 'none'}",
            f"  last_continuation_state: {status.last_continuation_state}",
            f"  last_continuation_action: {status.last_continuation_action or 'none'}",
            f"  last_continuation_status: {status.last_continuation_action_status or 'none'}",
            f"  last_continuation_response: {status.last_continuation_response or 'unavailable'}",
            f"  last_outcome_state: {status.last_outcome_state}",
            f"  last_goal_closure: {status.last_goal_closure}",
            f"  last_outcome_response: {status.last_outcome_response or 'unavailable'}",
        ]
        return "\n".join(lines)

    def _followup(self) -> str:
        status = self._application.temporal_followup_status()
        lines = ["Temporal follow-up", f"  state:         {status.state}"]
        if status.state in {"pending", "due_pending"}:
            lines.extend((
                f"  delay_seconds: {status.delay_seconds}",
                f"  remaining_s:   {status.remaining_seconds}",
                f"  purpose:       {status.purpose}",
            ))
        return "\n".join(lines)

    def _status(self) -> str:
        summary = self._application.summary()
        runtime = "\n".join(
            (
                "Runtime",
                f"  profile:       {summary.profile_id}",
                f"  name:          {summary.profile_name}",
                f"  lifecycle:     {summary.lifecycle_status}",
            )
        )
        return (
            f"{runtime}\n\n{self._platform()}\n\n{self._hardware()}"
            f"\n\n{self._body()}\n\n{self._presence()}"
        )

    def _platform(self) -> str:
        snapshot = self._application.runtime_state.platform
        if snapshot is None:
            return "Platform\n  state:         unavailable"
        return self._render_platform(snapshot)

    def _render_platform(self, snapshot: PlatformSnapshot) -> str:
        value = lambda item: "unknown" if item is None or item == "" else str(item)
        decimal = lambda item, digits=1: (
            "unknown" if item is None or not math.isfinite(item) else f"{item:.{digits}f}"
        )
        loads = (
            "unknown"
            if snapshot.load_averages is None
            else ", ".join(decimal(load, 2) for load in snapshot.load_averages)
        )
        total = self._mib(snapshot.memory_total_bytes)
        available = self._mib(snapshot.memory_available_bytes)
        ratio = self._memory_ratio(snapshot)
        memory = (
            f"{available} / {total} MiB available ({ratio * 100:.1f}%)"
            if total is not None and available is not None and ratio is not None
            else "unknown"
        )
        age = max(0.0, self._monotonic() - snapshot.captured_monotonic)
        return "\n".join(
            (
                "Platform",
                f"  hostname:      {value(snapshot.hostname)}",
                f"  model:         {value(snapshot.model)}",
                f"  system:        {value(snapshot.system)}",
                f"  release:       {value(snapshot.release)}",
                f"  machine:       {value(snapshot.machine)}",
                f"  python:        {value(snapshot.python_version)}",
                f"  state_age_s:   {age:.1f}",
                f"  uptime:        {self._uptime(snapshot.uptime_seconds)}",
                f"  load_averages: {loads}",
                f"  cpu_temp_c:    {decimal(snapshot.cpu_temperature_celsius)}",
                f"  memory:        {memory}",
            )
        )

    def _hardware(self) -> str:
        summary = self._application.summary()
        capabilities = ", ".join(summary.capabilities) or "none"
        return "\n".join(
            (
                "Hardware",
                f"  backend:       {summary.hardware_backend}",
                f"  physical:      {str(summary.hardware_is_physical).lower()}",
                f"  capabilities:  {capabilities}",
            )
        )

    def _body(self) -> str:
        state = self._application.runtime_state.body
        summary = self._application.body_summary()
        if state is None or summary is None:
            return "Body\n  state:         unavailable"
        capabilities = ", ".join(summary.capabilities) or "none"
        return "\n".join(
            (
                "Body",
                f"  backend:       {summary.backend}",
                f"  physical:      {str(summary.is_physical).lower()}",
                f"  capabilities:  {capabilities}",
                f"  yaw_deg:       {state.yaw_degrees}",
                f"  pitch_deg:     {state.pitch_degrees}",
            )
        )

    def _camera(self) -> str:
        summary = self._application.camera_summary()
        if summary is None:
            return "Camera\n  state:         unavailable"
        return "\n".join(
            (
                "Camera",
                f"  backend:       {summary.backend}",
                f"  physical:      {str(summary.is_physical).lower()}",
                f"  running:       {str(summary.is_running).lower()}",
            )
        )

    def _presence(self) -> str:
        state = self._application.runtime_state.presence
        if state is None:
            status, source = "unknown", "unknown"
        else:
            status = "present" if state.present else "absent"
            source = state.source
        return "\n".join(
            ("Presence", f"  status:        {status}", f"  source:        {source}")
        )

    @staticmethod
    def _mib(value: int | None) -> int | None:
        return None if value is None or value < 0 else round(value / (1024 * 1024))

    @staticmethod
    def _memory_ratio(snapshot: PlatformSnapshot) -> float | None:
        total, available = snapshot.memory_total_bytes, snapshot.memory_available_bytes
        if total is None or available is None or total <= 0 or not 0 <= available <= total:
            return None
        return available / total

    @staticmethod
    def _uptime(seconds: float | None) -> str:
        if seconds is None or not math.isfinite(seconds) or seconds < 0:
            return "unknown"
        whole = int(seconds)
        days, remainder = divmod(whole, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        clock = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{days}d {clock}" if days else clock


async def run_console_session(
    console: RuntimeConsole, terminal: AsyncLineTerminal,
    messages: ConsoleOperatorMessageChannel | None = None,
) -> None:
    """Run until quit, exit, or EOF, keeping pending input across output."""
    activate = getattr(terminal, "activate", nullcontext)
    set_attached = getattr(messages, "set_attached", lambda _: None)
    set_attached(True)
    try:
        with activate():
            await _console_session(console, terminal, messages)
    finally:
        set_attached(False)


async def _console_session(
    console: RuntimeConsole, terminal: AsyncLineTerminal,
    messages: ConsoleOperatorMessageChannel | None,
) -> None:
    style = getattr(terminal, "style", ConsoleStyle(False))
    terminal.write(f"\n{console.heading}\nType 'help' for commands.\n\n")
    input_task = message_task = None
    try:
        while True:
            if input_task is None:
                input_task = asyncio.create_task(terminal.read_line(style.prompt(console.prompt)))
            if messages is None:
                line = await input_task
            else:
                if message_task is None:
                    message_task = asyncio.create_task(messages.receive())
                done, _ = await asyncio.wait(
                    (input_task, message_task), return_when=asyncio.FIRST_COMPLETED
                )
                if message_task in done:
                    message = message_task.result()
                    message_task = None
                    rendered = style.operator_message(console.operator_message_prefix, message.text)
                    try:
                        display = getattr(terminal, "display", None)
                        if display is None:
                            terminal.write(f"\n{rendered}\n\n")
                        else:
                            await display(f"\n{rendered}\n\n")
                    except BaseException:
                        if message.delivery_attempt is not None:
                            message.delivery_attempt.finish('submission_unconfirmed', failure='output_error')
                        raise
                    else:
                        if message.delivery_attempt is not None:
                            message.delivery_attempt.finish('terminal_written')
                # Check the task itself: it may have completed during display.
                # Both a command and EOF must survive simultaneous delivery.
                if not input_task.done():
                    continue
                line = input_task.result()
            input_task = None
            if line is None:
                return
            report, should_exit = await console.execute_async(line)
            if report:
                attempt = delivery_attempt(report, channel=InteractionChannel.CONSOLE)
                try:
                    terminal.write(f"\n{style.report(report)}\n\n")
                except BaseException:
                    attempt.finish('submission_unconfirmed', failure='output_error')
                    raise
                else:
                    attempt.finish('terminal_written')
            if should_exit:
                return
    finally:
        tasks = [task for task in (input_task, message_task) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
