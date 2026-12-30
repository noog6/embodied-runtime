# Local runtime console

The local console shows the running runtime's current state and provides
explicit operator controls for cognition, Jobs, memory, and diagnostics.
Enter `status`, `body`, or `presence` at the profile-derived prompt to inspect
state. In the attached client, `quit` disconnects this terminal; in combined
`main.py --console` mode, it stops that runtime.

Use `cost` for today’s provider spending, `cost jobs 7` to rank Jobs over a week,
or `cost history 30` to compare days. See [expenditure](expenditure.md) for
Run details, attribution, retention and coverage.

## Attach to a running agent

Start through the existing foreground or systemd workflow. The checked-in Mira
configuration retains combined console mode, so explicitly select headless mode
for a continuous foreground process:

```sh
python main.py --config config/mira-agentic.toml --mode run
# In another terminal, under the same Unix user:
python console.py
```

The service renderer already selects `--mode run`; no terminal, service restart,
or configuration reload is needed when an operator attaches or leaves. The
handshake displays agent name, profile identifier, a fresh runtime instance ID,
and connection state. `help` comes from the runtime dispatcher. `quit`, `exit`,
EOF, terminal closure, SIGTERM, or a client crash disconnect only this terminal.
Ctrl+C clears input and resets history navigation; it does not cancel
accepted work or stop the runtime. Stop the runtime through the existing
process/systemd mechanisms. There is no new shutdown command.

The client owns the existing asynchronous terminal editor, colours, prompt,
rendering, and temporary command history. It imports no application, provider,
hardware backend, persistence store, or configuration loader and needs no API
credentials. The runtime owns a single `RuntimeConsole` dispatcher, application
state, conversation continuity, and all existing command authority checks.
Attaching changes no dialogue identity. Natural language after `ask`, quoting,
operator coordination, Job execution, and physical-resource arbitration use the
existing runtime paths. Paths such as `camera capture relative.jpg` are relative
to the **runtime's working directory** (the repository for generated services),
regardless of the client's directory. An absolute invocation such as
`/path/to/venv/bin/python /path/to/repo/console.py` works from another directory.

Connection options, also shown by `python console.py --help`:

| Option | Meaning |
| --- | --- |
| `--agent ID` | Select an exact profile identifier or full runtime instance ID; duplicate profile identifiers require an instance ID. |
| `--directory /absolute/path` | Use the private socket directory selected by runtime `--local-console-directory`. |
| `--socket /absolute/path/agent-INSTANCE.sock` | Connect to an explicit endpoint, bypassing discovery. |
| `--recover REQUEST_ID` | Inspect/wait for accepted work and retrieve its retained response without executing it. |
| `--no-color` | Disable colours; `NO_COLOR` is also respected. |

Exactly one discovered runtime is selected automatically. None produces an
actionable nonzero exit; multiple runtimes are listed and require selection.
One attachment is allowed per runtime. An attached client or legacy embedded
console causes a clear rejection of another client. Discovery probes do not
occupy the slot. Headless logs remain in journald and run history; the detached
console displays replies and operator messages, not a stream of runtime logs.

## Endpoint policy and troubleshooting

The deterministic default is `/tmp/embodied-runtime-<effective-uid>/`, ignoring
`HOME`, `TMPDIR`, and `XDG_RUNTIME_DIR`. Thus a normal systemd service and SSH shell
resolve the same endpoint directory despite different environments. It must be
owned by that user with mode `0700`; instance-unique sockets have mode `0600`.
Ancestors must be real directories owned by the user or the filesystem's system
owner and must not be group/other writable, except a system-owned sticky
directory such as `/tmp`. Symlinks, unsafe permissions, and wrong-owner sockets
are rejected. Linux `SO_PEERCRED` checks effective UID on both ends. This is a
same-user trust boundary, not isolation from a compromised same-user process.
There are no TCP listeners, remote endpoints, authentication credentials, or
network discovery in this feature.

Set `[runtime] local_console_enabled = false` or pass `--no-local-console` to
disable the listener. Explicit `--local-console` enables it again. Set
`local_console_directory = "/absolute/private/directory"` under `[runtime]`, or
pass `--local-console-directory`, to override the directory; use matching client
`--directory` or an exact `--socket`. CLI overrides TOML, then defaults. The
directory's parent must already exist. Diagnostics mode opens no listener.
An enabled listener setup failure is fatal, prints an actionable error, and
cleans up the application; it never claims console availability. Disabling the
listener leaves legacy `--console` usable.

For connection failures, check the service is running, use the service's Unix
user, inspect journald for `[CONSOLE] status=listening` or a setup error, and
check the directory and explicit selection. A custom service with `PrivateTmp`
or another filesystem namespace needs an explicitly shared private directory;
the repository's generated unit does not enable `PrivateTmp`. Runtime crashes
can leave stale sockets. Discovery bounds and reports failed probes, never
deletes their endpoints, and continues past them. After verifying an endpoint
is stale, an operator may remove it manually. Runtime startup never replaces
an existing socket; shutdown removes only its own socket with the same device
and inode. Excess stale entries require explicit `--socket` selection or manual
cleanup: discovery scans at most 256 entries and probes at most 64 endpoints,
eight concurrently. Handshake/connect/write waits are bounded to two seconds
per stage; an incomplete frame has a two-second deadline. An idle attached
terminal may remain connected indefinitely.

## Acceptance, reconnect, and delivery

The client prints a transport request ID before submission. Acceptance occurs
when the runtime records that ID and creates its independently owned command
task, **before** writing `accepted`. One command may be accepted at a time;
there is no pending command backlog. Disconnecting cannot cancel this task.
Reconnecting exposes the outstanding ID and refuses conflicting submissions
until that task finishes. Runtime shutdown still cancels owned execution through
normal cleanup, and explicit Job cancellation retains its existing meaning.

Each instance retains up to 16 complete recent command states/results for 15
minutes after completion, evicting the oldest on capacity pressure. Active work
does not expire. Expiry is checked on access and by a 30-second cleanup task.
The reconnect handshake lists retained IDs and output-confirmation state; an
outstanding response is recovered automatically. For a completed response use:

```sh
python console.py --agent INSTANCE_ID --recover REQUEST_ID
```

Recovered text is labelled **Recovered response**. Recovery only reads retained
output: it creates no cognition turn, administrative mutation, or Job episode.
Transport IDs map to existing runtime `REQ...` identifiers where the dispatcher
produces one; normal request/result text remains present. Results are transferred
in pages of at most 16,000 Unicode characters, preserving complete long responses
without frame truncation. The client holds an unfinished line across pages and
writes the final text with its trailing newlines before restoring the active
prompt, preserving both the reply ending and any input draft. Retention is
bounded by result count and age, and its memory use follows the full sizes of
those results; it is not a durable store.

Unknown/expired IDs are reported explicitly. A runtime restart has a new instance
ID and can lose all transient results. The client reports a lost connection and
does not automatically reconnect or resubmit. A lost acceptance acknowledgement
can leave execution uncertain: inspect/recover the printed ID, and use existing
request/Job history when appropriate. Do not infer that an unknown ID did not
execute. There is no exactly-once execution or delivery guarantee across crashes.

The wire format is version 1: four-byte unsigned big-endian byte length followed
by a UTF-8 JSON object with an explicit `type`. Unsupported versions are rejected.
Messages cover `hello` (discovery/attachment), `command`, `accepted`, `rejected`,
`status`, paged `response`, `notification`, `receipt`, and `error`. Frames are
limited to 128 KiB and commands to 64 KiB of UTF-8, subject also to the encoded
frame limit. Oversize commands are rejected before execution. This accommodates
2,000-character Job descriptions and bounded Workspace reads;
larger aggregate responses use pages. There is no Python object deserialization,
shell execution transport, or generic RPC interface. At most 16 connection
handlers exist. Output has no unbounded queue: the handler and notification pump
share a write lock with a two-second total wait/write deadline.

A configured route, attachment, acceptance, execution completion, and response
delivery are separate facts. Merely completing work does not create a successful
delivery receipt. Each response retrieval begins an attempt; only a client
receipt after writing/flushing the complete response records `terminal_written`.
A socket write alone proves no terminal output. Even `terminal_written` does not
prove human reading or acknowledgement. A repeat recovery may display the same
text again but does not repeat execution.

Console-directed operator notifications and deliveries use the existing route
and receipt model. With no attachment, delivery fails as `not_submitted`; it
does not queue offline or fall back to SMS. When attached, there are at most 16
queued messages of at most 64 KiB each and 16 awaiting terminal receipts. Queue
acceptance records `queued`, not human delivery. A terminal receipt advances it
to `terminal_written`; disconnect/write failure leaves unconfirmed output and
drops pending messages. Missing receipts/full output disconnect a slow client.
Notifications have no recovery, persistence, automatic retry, or durable backlog.
Command-result retention is independent of this lossy notification policy.

## Commands and the combined migration mode

`jobs` lists every durable Job with its ID, enabled state, title, and latest
Run ID. **Finished at (UTC)** shows when that same Run became terminal. A Job
without history shows dashes in both Run columns. A pending or running Run shows
its status beside its ID, such as `RUN1253 (running)`, with a dash for the finish
time. Use `job show JOB<n>` to see the Job's assignment and `job runs JOB<n>` to
inspect its Run history.

`job simulation budget` shows [daily research limits](simulation.md#daily-research-budget),
remaining worker time, known cognition cost and any reason to block a new
episode. This local command has no provider cost.

For [autonomous research](simulation.md#autonomous-research-campaign), use
`job simulation campaign create 7 14:00` to draft seven calendar days with a
14:00 local start each day. Add `--hourly` for one opportunity each local
hour starting at 14:00 on the first date, continuing overnight. Combine
with `--adaptive` in either order. Daily budgets stay shared. Review `job simulation campaign status` before
`job simulation campaign start`. The same prefix accepts `pause`, `resume`,
`stop` and `report`. No ordinary Job schedule grants this authority.

For a terminal adaptive win, `job simulation campaign preview JOB<n> RUN<n>`
shows the proposed [one-use delegation](simulation.md#one-delegated-successor-mira-057).
Only `job simulation campaign delegate JOB<n> RUN<n> <preview-id>` authorizes
paid follow-up work. Inspect the nested successor in status and use
`job simulation campaign revoke JOB<n> RUN<n>` to withdraw it.

Append `--adaptive` to `job simulation start` or to
`job simulation campaign create 7 14:00` to allow
[refinement and matched checks](simulation.md#adaptive-gait-research)
using retained candidates. Existing campaigns keep their original protocol.

`job simulation research JOB<n>` shows [cumulative gait research](simulation.md#research-continuity)
across campaigns and manual trials. It reads the local ledger without starting
work or calling a model.

`job simulation history JOB<n> [RUN<n>]` reads the five latest
[experiment attempts](simulation.md#experiment-ledger) or one Run's attempts.
This command never launches a worker.

`job simulation candidates RUN<n>` reads [candidate evidence](simulation.md#candidate-evidence)
for one recorded search, including both reference controllers.

`job files JOB<n> [directory]` lists at most one bounded Workspace directory
page without recursion. `job file JOB<n> <logical-path> [offset_chars]` reads at
most 8,000 Unicode characters by default and reports its SHA-256 content version, byte
size, returned range, and continuation offset. Both commands are read-only,
require an existing Job, use logical paths rather than host paths, and never
create a Workspace. The console has no Workspace write or delete command.

`attention` reports whether initiative is enabled, its idle/in-flight/completed/
failed state, latest trigger and source, latest action/status, and the latest
bounded autonomous response when available. That response is volatile diagnostic state shown only
by this command; aggregate `status` and logs exclude its content, and later
cognition never receives it.

Initiative uses independent permissions. No flags means operator-only
cognition; `--initiative` permits bounded read-only `inspect_self`,
`observe_scene`, `recall_memory`, or `inspect_run_history` acquisition where
available and the single bounded
`schedule_followup` semantic effect; `--initiative-actions` permits
`orient_body` on a nonphysical body; and `--initiative-messages` permits
`address_operator`. The latter requires a configured operator delivery route:
the enabled local-console endpoint (default), legacy `--console`, or enabled SMS.
Headless mode preserves SMS notification selection when SMS is enabled, while
keeping the local console available for operator commands. Otherwise it selects
the configured console; embedded `--console` mode also retains console selection.
Attachment, detachment, and delivery failure never switch the selected route.
No flag silently enables
another. With both effect permissions, both tools are offered but the runtime accepts
only one semantic effect unless bounded continuation is explicitly enabled; the
read-only acquisitions have a separate budget (two by default). Goal
closure requires initiative only and still runs only after an actual semantic
effect, never after read-only acquisition alone.

The console concurrently waits for selector-based input and a transient outbound
message queue. The queue accepts runtime-originated notifications and
operator-directed deliveries requested through the current console or another
dialogue channel. Both are non-dialogue deliveries and create no pending console
reply, cognition episode, or extra WorkingMemory turn. There is no new `send` or
`deliver` command: delivery is requested through normal `ask ...` or voice
cognition. It renders an accepted message immediately as `Mira: ...`, keeps
the input wait alive, and redraws the prompt, draft, and cursor. This uses no stdin executor, polling, or
sleep loop. EOF, quit, cancellation, and shutdown clean pending waits. Questions
are delivered once and create no pending reply. Messages are not a console
history, RuntimeState, WorkingMemory, or EventBus history.

Run `python main.py --console` for the compatible combined process/console. Its
quit, exit, EOF and configured shutdown interrupts still stop the runtime, and it
occupies the attachment slot for its entire lifecycle. Normal
full-agentic Mira startup uses
`python main.py --config config/mira-agentic.toml`; the file selects console mode
and the established initiative permissions. See [Runtime startup
configuration](configuration.md) for its strict schema and CLI override rules. Platform
sampling continues while it waits, but routine platform heartbeat logs are
suppressed in this interactive mode. Authoritative platform state still updates,
and thermal and memory-pressure warnings and clear transitions remain active.
Non-console/headless operation retains the normal heartbeat logs. Reports read
application-owned authoritative state and never probe a platform, hardware
backend, or body pose.

The interactive console uses restrained semantic ANSI colours solely to improve
human scanability. Mira's operator messages are presented in bright magenta/pink,
the prompt is subdued cyan, and known diagnostic states and first-party log
categories receive consistent semantic colours. The underlying messages, state,
and log words remain plain semantic text. First-party structured log timestamps
are visually subdued in ANSI mode, without changing their text, format, or
spacing. Colour is enabled only when the output stream is a TTY; redirected
output and logs are therefore plain. Set `NO_COLOR` (to any value), or pass
`--no-color`, to disable colour explicitly.

The supported commands are exactly:

- `status`, `platform`, and `hardware` for existing reports;
- `body` and `body orient <yaw> <pitch>` for body state and the semantic body API;
- `camera status` and `camera capture <output_path>` for the configured camera;
- `presence` for current semantic presence;
- `simulate presence <on|off>` for explicitly synthetic development input;
- `ask <message>` for one independent text cognition request;
- `voice` to start one bounded voice session;
- `memory` for working-memory count/capacity metadata (not retained text);
- `job update JOB<n> [--title <text>] [--description <text>]` updates the supplied
  fields of a durable Job for future occurrences. Supply at least one option.
  Each option takes one value and can appear once, in either order. A title must
  contain non-whitespace text, and `--description ""` clears the description.
  Quote values that begin with `--`. The command is rejected while the Job has
  an active JobRun. See [Jobs](jobs.md#persistence-shutdown-and-restart).
- `job assign <request>` to [authorize one report](jobs.md#one-time-report-assignments)
  if the agent finds no matching responsibility. Supply the entire request on one line.
- `job notify JOB<n> completed|power_attention_required|power_recovered sms once|each <hours>`
  to authorize [finite SMS notices](jobs.md#finite-sms-notices) for 1–168 hours
- `job notices JOB<n>` to inspect notices and their latest receipts
- `job unnotify N<n>` to cancel an active notice independently of its Job
- `job schedule JOB<n>` to inspect the single durable schedule;
  `job schedule JOB<n> daily HH:MM [--timezone ZONE]` or
  `job schedule JOB<n> hourly [--minute M] [--timezone ZONE]` to replace it;
  `job unschedule JOB<n>` to remove it. Hourly minute defaults to 0 and must be
  an integer from 0 through 59; omitted timezone uses the application timezone.
  See [wall-clock scheduling](jobs.md#daily-and-hourly-wall-clock-activation) for
  DST, contention, restart, and durable deduplication semantics;
- `job trigger JOB<n> runtime_ready` to offer an enabled Job once
  when each future runtime instance becomes ready; `job trigger JOB<n>` reports
  configured triggers and `job untrigger JOB<n> runtime_ready` removes it;
- `job precheck JOB<n>` to inspect [startup prechecks](jobs.md#startup-prechecks).
  Append a window in minutes (1–1440) to enable reuse for this readiness
  trigger, or `off` to remove it. Defaults to off. The preview explains
  current eligibility separately from the last startup decision. Supplying
  minutes again resets the baseline even when the value is unchanged.
- `memory clear` to synchronously forget all retained session turns without
  changing runtime state or configured backends;
- `memory persistent`, `memory entity add`, `memory entity find`, `memory alias
  add`, `memory find`, `memory add`, `memory show`, and `memory list` for the
  persistent-memory administration described below;
- `goal` to show the current intentional state;
- `goal clear` to apply an explicit local operator override without changing
  RuntimeState or WorkingMemory;
- `attention` to show the latest volatile initiative and outcome diagnostics;
- `followup` to show the pending temporal follow-up and `followup clear` to
  cancel it;
- `runs` to list at most the newest 20 recorded runs, `run show R<n>` to inspect
  validated metadata, and `run grep R<n> <text>` for at most 50
  case-insensitive literal (not regex) log matches with line numbers;
- `help` (or `?`), `quit`, and `exit`.

Only the `simulate` namespace denotes synthetic input. It translates to the
ordinary semantic presence-ingestion API with source `virtual_scenario`.
Command vocabulary is case-insensitive, while `shlex` parsing preserves payload
tokens and reports malformed quoting without a traceback. EOF also ends cleanly.
The text following `ask` is instead treated as raw natural-language payload, so
apostrophes and punctuation do not require shell quoting. Cognition errors are
reported without ending the console session.

Run browsing reads only exact identities beneath the CLI-selected history root;
it accepts no arbitrary paths and does not follow run or artifact symlinks.
Malformed history is reported without a traceback. A persisted `started` status
is displayed as historical fact, never inferred to mean running or crashed.
These administrative commands do not enter cognition, WorkingMemory, runtime
state, persistent memory, or self-inspection. See [Run history](run-history.md).

During shutdown, `[APP] stopped` means that application-owned resources have
finished stopping. The subsequent `[PROCESS] asyncio_cleanup` duration measures
runner cleanup (including pending-task, async-generator, and default-executor
shutdown), and `[PROCESS] main status=returning` is the final boundary before the
CLI returns toward interpreter exit. A bounded thread line reports any live
non-daemon threads that could still hold the process open.

## Input editing and interrupts

On an interactive terminal, Up/Down browse the last 500 nonblank commands from
this console session without wrapping at the oldest entry. Down past the newest
entry restores the unfinished draft. Recalled commands are editable copies;
Enter submits the edited text and adds a new history entry. Spacing, quotes,
Unicode, and repeated submissions are preserved. This history is private,
memory-only, discarded on session exit, and has no model-facing API or new
logging. It is separate from durable run browsing and conversation history.

Left/Right, Home/End, Backspace, and Delete edit one logical input line. Long
commands may wrap over screen rows; they remain one command, including while
resizing the SSH terminal or receiving operator messages and runtime logs.
Bracketed paste replaces pasted line breaks with spaces; there is no multiline
syntax or multiline editor. `--no-color` and `NO_COLOR` disable styling while
retaining the terminal controls needed to edit. When stdin or stdout is not a
TTY, the original asynchronous plain line reader is used; redirected stdout
receives no editor escape sequences.

In combined `main.py --console` mode, the default `--ctrl-c-shutdown auto`
clears unfinished console input and resets
history navigation. It never submits the draft or interrupts executing commands,
cognition, Jobs, or the runtime. `--ctrl-c-shutdown enabled` requests graceful
shutdown instead. `disabled` also keeps headless mode running on Ctrl+C. These
values can be set as `ctrl_c_shutdown = "auto"` under `[runtime]` in TOML;
explicit CLI overrides TOML, then defaults. `auto` enables shutdown without a
console. `exit`, `quit`, EOF (Ctrl+D at an empty prompt), and SIGTERM retain
graceful shutdown. Signal handlers remain installed through application cleanup,
so repeated interrupts cannot escalate into asyncio's default interrupt handling.
Signals arriving after quit, EOF, or diagnostics have begun application cleanup
wait for that cleanup to finish. They only cancel console/diagnostics execution
while startup or commands are still active. Task cancellation remains independent
and propagates; cleanup errors are not converted into successful signal exits.
The separately attached client always uses the clear-input behavior; it has no
runtime shutdown policy option.

The interactive implementation uses `prompt_toolkit` 3's async API rather than
custom raw-mode escape parsing, Unicode width calculations, and wrapped-row
redrawing. It uses selector input, not blocking `input()` in an executor. Terminal
mode, input readers, output routing, and previous signal handlers are restored
on exit or failure. Matching terminal-bound Python stdout/stderr and the runtime's
duplicated stderr logging handler use redraw-aware output. Redirected log/file
streams retain their destinations. Native code or subprocesses writing directly
to the terminal file descriptor bypass this Python routing and can still disturb
the display; redraw with Ctrl+L if needed.

The supported target is Python 3.13 on Linux/Raspberry Pi OS over a UTF-8,
VT100-compatible SSH terminal with an accurate `TERM`. Display width for unusual
emoji or combining sequences depends on terminal/font agreement with Unicode
width tables. Terminals without cursor-position reports may use
`PROMPT_TOOLKIT_NO_CPR=1` to suppress the library's capability warning. Windows
console signal behavior is not covered by these Linux PTY tests.

### Manual acceptance on the Pi over SSH

Use an isolated foreground launch with virtual hardware; leave the live service
alone. Install the project dependencies in the development virtual environment,
then run `python main.py --hardware virtual --camera none --console --no-color`.

1. Submit a long harmless command such as
   `job add "SSH history check" --description "a deliberately long description with spaces and quotes to wrap across several rows"`
   with Jobs disabled; the rejection is expected and does not create a Job.
   Type a draft, press Up, edit within the recalled command with Left/Right,
   Home/End, Backspace/Delete, and Enter. Recall again to verify the original
   entry, and use Down to restore a draft. Include `café 界` to check UTF-8.
2. Resize the SSH window while editing a recalled command. Keep the cursor in
   its middle and check that typing inserts at that position. While a runtime
   log or operator message arrives in an authorized development session, check
   that text and cursor survive. Automated PTY tests inject both kinds of output
   without requiring cognition, credentials, or hardware.
3. Press Ctrl+C repeatedly on a draft, then submit `status`. Check that no draft
   was submitted and the runtime still responds. In a development session with
   an authorized cognition request running, repeat Ctrl+C and verify it finishes.
4. Use `quit`, relaunch, and verify history is empty. Repeat with `exit` and with
   Ctrl+D at an empty prompt; verify normal shell echo and cursor behavior.
5. Relaunch with `--ctrl-c-shutdown enabled`; Ctrl+C should stop cleanly. Launch
   with `--mode run` and no console; default Ctrl+C should also stop cleanly.
   With `--mode run --ctrl-c-shutdown disabled`, Ctrl+C should leave it running;
   send SIGTERM to that isolated PID to stop it.
6. Run `printf 'status\nquit\n' | python main.py --hardware virtual --camera none --console --no-color > /tmp/console-check.txt`
   and verify ordinary text with no editor escape sequences.

Automated focused checks (the `test` extra adds the `pyte` screen emulator):
`python -m pip install -e '.[test]'`, then
`python -m unittest tests.test_terminal_editor tests.test_console_signals tests.test_console tests.test_configuration tests.test_runtime tests.test_interaction tests.test_logging_config tests.test_console_style tests.test_run_history`.

With `--initiative-continuation`, `attention` additionally reports the latest
continuation state, action, action status, and bounded response. The flag
requires initiative plus both action and message permissions; the latter still
requires `--console`. It permits one independent second request only after an
applied first effect, and that request may use at most one different capability.
Thus one attention episode can request at most two distinct semantic effects.
Rejected first effects are not retried or followed by a continuation. The
`CONTINUATION` log category uses the existing high-attention colour palette.

## Platform attention option

`--initiative-platform-attention` requires `--initiative` and adds existing
platform thermal-warning and memory-pressure raised/cleared transitions as
attention sources. Without it, initiative retains its reflex-body-only default.
The flag grants no additional effects: temporal scheduling comes from the base
initiative policy, while action, message, continuation, and goal-closure
permissions remain independent. The `attention` command naturally reports the
latest observation kind and source through its existing trigger/source fields;
it is not an event viewer. Contending observations are deliberately suppressed,
not queued.

## Inspection diagnostics

`attention` includes volatile last-inspection state, area, and status. There is no
inspection console command; use ordinary `ask` cognition. Inspection facts are
not retained in diagnostics. See [Bounded semantic self-inspection](self-inspection.md).

## Temporal follow-up control

`followup` shows either `state: none` or the one pending or due-pending
follow-up's bounded relative delay, remaining seconds, and purpose. `followup
clear` cancels it.
There is intentionally no add/list/scheduler command. `[TEMPORAL]` logs use a
restrained colour and omit purpose text. See
[Bounded temporal follow-up](temporal-followup.md).

A temporal `followup` state of `due_pending` means its timer is due and its one
exact-goal attention opportunity is waiting for the current single-flight episode
to finish. Self-inspection remains `temporal_followup_pending=true` in both
`pending` and `due_pending`; goal change, clear, completion, or shutdown removes it.

## Attention episodes

`ask <message>` labels its operator episode with source `console`.
`job assign` uses a separate console decision and can admit a single report
episode. It has no general dialogue tools. `attention` separates shared current/last episode lifecycle fields
(including trigger and source) from the last autonomous-initiative diagnostics;
it never displays the operator utterance as an episode concern.

# Memory commands

`memory` and `memory clear` continue to inspect and clear bounded, volatile
working memory. Durable operator administration uses `memory persistent`,
`memory entity add`, `memory entity find`, `memory alias add`, `memory find`,
`memory add`, `memory show`, and `memory list`. Durable lookup is exact after
case/Unicode/whitespace normalization; it is not fuzzy or semantic. Full syntax
is documented in [`persistent-memory.md`](persistent-memory.md).

Workspace listings distinguish images and show media type, dimensions, encoded
size and exact content version. `job file` remains text-only. Image capture, save,
interpretation and MMS delivery use ordinary `ask` episodes; see
[Workspace image operator commands](workspace-images.md#post-merge-validation-for-the-operator).

To authorize one operator image save, enter a complete standalone command such as
`ask save image {"job":"JOB7","path":"photos/frame.jpg","mode":"create"}`
with an existing exact Job and intended path/mode. Natural-language save requests
do not grant durable-write authority. The runtime enforces the scope before
storage; capture and save remain separate budgeted operations.

## Carry-forward focus administration

`job focus enable|disable|show JOB<n>`, `job focus snapshot RUN<n>`,
`job focus seed JOB<n> RUN<n> --question "Question?" [--status open|blocked]
[--blocker "Explanation"]`, and `job focus clear JOB<n> --reason "Explanation"`
use exact catalog IDs. Mutation rejects any live context for the same Job. Seed
requires an exact completed source Run belonging to that Job and records operator
authorship; its source reference does not establish that its text appeared in the
report. See [Carry-forward Job focus](job-focus.md) for bounds, transaction and
provenance rules, and the manual JOB15/RUN391 pilot.

Procedure administration and the exact `job procedure` command grammar, including
explicit experimental Job setup and retained Run inspection, are documented in
[Job procedures](job-procedures.md).
`job procedure compare JOB<n>` queues the setup-created experiment's exact
active/pending comparison and returns its trial ID; repeating it reuses the same
campaign. `job work` and `job procedure snapshot RUN<n>` show captured/supplied
guidance and runtime comparison decisions, preserving rejections through outcome
correction and showing `not recorded` for legacy evidence. `job procedure trials
JOB<n>` includes scored progress and any distinct consumed budget. `job procedure
trial TRIAL<n>` shows a concise recommendation; add `--details` for full snapshots,
attempts and tool traces. Activation remains an explicit operator command.

## Preserve a retained response

Use the trusted console to transfer an exact assistant reply into an existing
Job workspace. First check the reference, channel, timestamp and preview.
Choose a separate path if a Job has already created a draft.

```text
job responses
job files JOB3
job save-response JOB3 CONV41 proposal-original.md
job file JOB3 proposal-original.md
```

`job responses` previews the ten latest retained assistant replies across
channels. Older retained CONV references work too. The save command uses
create-only publication and reports the source reference, destination, byte
count and content version. It copies only authored text, with no model call,
added heading or newline. Missing, empty or marker-terminated responses and
writes over 16 KiB are refused. If durability is unconfirmed, inspect the
destination before retrying. Workspace readers may now see this text, so
check the destination's sharing scope first. The copy is historical material
and carries no authority to act. It does not advance a JobRun.

## Synthetic inventory receiving

MIRA-077 adds two explicit commands for an attached local Linux console under
the Cog profile. The operator needs a separate, active receive grant and a
compatible broker. No write authority comes from a stock query.

```text
inventory receive 4 "ESP32 boards" "Blue drawer"
inventory receipt <original-request-id>
```

Use a whole number from 1 to 1000 and two double-quoted fields, each 1 to
80 printable characters with an alphanumeric character and no surrounding
whitespace or embedded quotes. One lot starts untested and unassigned.
Use this only for new synthetic arrivals. Do not encode corrections,
condition, assignment or serial numbers in the name.

Save the 32 lowercase hex digits printed at submission. If the acknowledgement
is lost, look up that ID under active authority for the same store. Check
with the operator responsible for the store if still uncertain. Never issue
another receive to check the outcome. For an explicitly separate arrival
matching a previous lot, append ` additional <matching-lot-uuid>` to the
original receive command after the broker requests confirmation.

A receipt establishes a recorded intake. Physical stock and fresh aggregate
availability require separate evidence. No SMS, Job, model or embedded
console path can invoke this command through the new dispatch.

### Persistent synthetic availability

With a separately commissioned projection window, ask the local Cog
console how many spare components are available. The same aggregate
reader can use a fresh item-only snapshot of the persistent synthetic
store. Receiving untested stock does not increase confirmed spares.
The console never opens the writer database. Read and receive permissions
are independent. No SMS, Job or live-stock access is added.

A new receipt invalidates the previous snapshot before commit. An operator
must publish a fresh generation before another current count is available.
Do not use an earlier answer as current stock. A stopped reader requires
fresh authorization. See [observation checks](responsibility-continuity.md#persistent-synthetic-observations).

For “How many spare robotics components do we currently have available?”
a complete synthetic observation can confirm zero. If no fresh observation
is obtained, the console answers that current availability cannot be verified
and gives no count. A historical question is separate. See
[evidence freshness](responsibility-continuity.md#evidence-freshness).

## Local production inventory

Only an attached console on the cog profile with LAB_INVENTORY=lab.v1 can
use the installed local broker. This grants standing access to the local
service identity. It is independent of the synthetic inventory commands.

```text
lab help
lab receive 2 "Servo" "Drawer A"
lab list
lab find "Servo"
lab update LOT condition tested-good
lab update LOT assignment "Robot A"
lab update LOT assignment ""
lab update LOT quantity 1
lab available
lab receipt ORIGINAL_REQUEST_ID
```

Replace LOT with the full returned ID. Every receive is a new untested lot.
Reconcile an uncertain write by its original console ID before doing anything
else. An absent receipt alone cannot rule out an in-flight operation.
Use lab list OFFSET for another page. By default only explicit lab commands write.
In this mode the supported all-stock question, e.g. “ask How many spare
robotics components do we currently have available?”, goes directly to the
broker. Other chat remains ordinary dialogue. Use lab available for a fresh
count. SMS and conversational changes require the separate opt-in below.

### Conversational inventory v0.2

With LAB_INVENTORY=lab.v1 and LAB_CONVERSATION=console or both on the cog
profile, the legacy console parser accepts `ask` followed by one of these requests.
[SMS](sms.md#operator-inventory) requires conversational tools. Examples use fictional lots.

- How many spare robotics components do we currently have available?
- Show my inventory
- Find boards in inventory
- Please add four boards to inventory in Drawer A
- Inventory: I just received four boards. They're in Drawer A.
- Inventory: move boards to Drawer B
- Inventory: mark boards as tested-good
- Inventory: assign boards to Rover
- Inventory: unassign boards
- Inventory: set quantity of boards to 3

The two intake examples are alternatives. Each creates a separate untested
lot if accepted. Use a unique exact name or lot UUID for changes. Quantity
is absolute. A conflicting, ambiguous or mixed request requires a complete
new instruction. No implicit subject from earlier chat. For unsupported
names use the original explicit lab commands. No split, delete or bulk change.
In v0.2 the shared local parser accepts bounded English patterns, not arbitrary prose.
Recognized requests bypass model inference. Other dialogue has no stock
authority. Only a production response with a receipt confirms a write.

### Inventory tools v0.3

Set LAB_TOOLS=v3 alongside the v0.2 settings with the matching v0.3 broker.
Use attached console `ask` or [operator SMS](sms.md#operator-inventory).
Cog can select inventory_search, inventory_available, inventory_receipt,
inventory_receive or inventory_update within the current request. Exact
whole-lot instructions still constrain updates. Repeat ambiguous requests
with a unique name or ID. Use explicit `lab` commands to bypass cognition.

Try `ask Inventory: add one Model Z cell 7.4 V, 8 Wh, and 35C`. Check the
proposed name and count before replying `ask Battery drawer` or `ask cancel`.
A location reply such as `ask It is on my work desk` can complete that
draft. In v0.3.1, local clarification keeps the original ten-minute
deadline. A new command or cancellation ends the dialogue. A complete
intake with explicit quantity and place can commit immediately.
New lots default to untested and unassigned. Check the production receipt
and search before retrying an uncertain write. Restart clears pending
dialogue. Removing LAB_TOOLS restores the v0.2 parser.

#### Operator choice in v0.3.2

The authorized operator dialogue offers inventory tools alongside ordinary
tools. Cog selects the action. A tool call still needs operator evidence
and broker validation. New lots can carry an explicitly reported condition
of untested, defective or tested-good. A photo cannot establish condition.
For example, after receiving a module through dialogue, try
`ask Update the module we just added to "not working"`. The broker validates
the most recent intake reference, description and current stock revision
before setting defective. For earlier receipts or after restart use
`lab update LOT condition defective` with the exact ID from `lab list`.

#### Conversational intent in v0.3.3

The v3 path leaves scope, negation, corrections and action selection to
Cog. For a proposed text change Cog checks the fixed fields against the
whole message in a separate model decision. This costs an extra call and
uses the existing turn budget. No extra operator approval is required.
A missing or inconclusive review cannot dispatch the proposal. Literal
field and quantity checks still apply. Use digits for counts above twelve.
Only the broker receipt confirms a write. The optional v0.2 parser stays
separate. Explicit lab commands still bypass the model.

### Cog-mediated operations in v0.4.0

Keep the v3 feature setting and upgrade the broker and runtime together.
Direct lab commands remain local console controls. Use `ask` to talk to
Cog. For example, ask for a short stock list and how many units count as
spares. The two questions use different observations. Cog can request
additional facts, describe a verified change or ask a focused question.
The console remains available to reconcile uncertain outcomes.

The previous v0.3 instruction to inspect a raw receipt applies to local
administration. Dialogue receives a summary after receipt verification.
No SMS command or pagination syntax is required. See the
[operator path](responsibility-continuity.md#inventory-dialogue-audit-v040).

### Condition investigations in v0.4.1

Try `ask Is any of our inventory known to be faulty?` or ask for each
lot's condition. Cog can check every recorded unit without a search term.
Counts distinguish tested-good, untested, defective and other labels.
The reported examples are bounded. A complete count can accompany an
incomplete list of names. Condition alone cannot establish availability.

### Named condition changes in v0.4.2

Use ordinary dialogue such as `ask Mark the DDR4 RAM defective` only for
a real change. Cog can investigate and propose the change in one turn.
The paired broker checks all lots for a unique match and verifies the
stored condition. Use the local console to reconcile an uncertain reply.
The recent-intake route retains its separate receipt and expiry checks.
