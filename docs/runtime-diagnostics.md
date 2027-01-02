# Bounded Runtime Diagnostics

**Bounded Runtime Diagnostics provides evidence, not authority.** It is a small
runtime-owned instrument panel exposed through the existing cognition tool path.
Diagnostic calls consume ordinary read slots. Operators can use them throughout
the [configured allowance](configuration.md). Jobs have two ordinary attempts
and may qualify for [one verification](responsibility-continuity.md#one-optional-verification-read).
The library-level `RobotApplication` default disables diagnostics. Normal Mira CLI
composition explicitly enables them; when disabled they are neither projected nor
directly executable.

The `attention` console status reports separate current **Operator lane** and
**Autonomous lane** sections, allowing both active episode IDs, sources, concerns,
and goal bindings to be inspected without choosing a misleading singleton
"current" episode. The last-completed episode remains a runtime-wide diagnostic.

## Tools and bounds

* `inspect_runtime_health({})` returns current lifecycle/run identity, elapsed time,
  profile and backend identity, the already-captured `PlatformSnapshot`, capability
  availability, and a small counter selection. Missing platform evidence is `null`.
* `inspect_events({component?, severity?, since_seconds_ago?, limit?})` queries only
  the current process's bounded `RunObservability` ring. The maximum limit is 25,
  lookback is at most 3,600 seconds, filters are exact, and results are newest first.
  Serialized JSON is capped at 24,000 characters by dropping the oldest selected
  events first, preserving valid JSON and setting `truncated=true`.
  It has no pagination or access to evicted events and does not persist events.
  Sensitive metadata keys are omitted. Inspection itself does not add an event, so
  a query cannot contaminate its own result.
* `inspect_effective_config({})` projects only effective profile/hardware/timezone,
  initiative switches, Job availability/auto-continuation/heartbeat/step and poll
  limits, voice availability/wake words/TTS mode, selected camera/cognition/body
  backends, and memory availability. It never dumps TOML, paths, environment
  variables, keys, credentials, passwords, provider secrets, or startup prompts.
* `inspect_job_runtime({})` reports the current occurrence and up to eight live contexts.
  A working Cog PO-0008 context can include rocker_observation. This reads a
  bounded worker summary under the current submit grant. Counts mean the
  last fully written ledger row, with phase and generation for the next
  episode. The last completed checkpoint may be zero. The observer samples
  every five seconds. Host CPU percentage covers a sampling interval, disk
  space covers worker storage, and optional CPU temperature is in millidegrees
  Celsius. Use inspect_runtime_health for available memory and load.
  A sample older than 30 seconds is stale. Five minutes without a new visible
  row is quiet. Neither proves a stall. Counts can lag buffered writes.
  The linear ETA after warmup is rough because episode lengths differ.
  Never infer completion from a full ledger. Missing, invalid or retired
  grants yield unavailable data. An inspection reports historical_review. An idle runtime
  returns `status=idle` and `job_state=no_active_job`. For standing responsibilities,
  use the separate operator [catalog lookup](jobs.md#catalog-lookup).
  Active output keeps Job,
  JobRun, Task, TaskGoal, and distinct ActiveGoal identity;
  continuation state/readiness/budget/delay/event; evidence-backed counters;
  non-authoritative bounded semantic continuity; and wake evidence separate.

All results are compact JSON with `status`, evidence source, observation timestamp,
bounded scope/completeness, and the current run ID. A small `unknowns` map records
known absence reasons such as `not_reported`, `unavailable`, or `unknown` without
wrapping every value. Invalid fields or bounds receive a structured
`status=rejected` result rather than expanding authority.

## Authority boundary

`inspect_self` remains the coarse semantic inspection surface for network, storage,
camera, and runtime facts. Diagnostics provide narrower structured runtime evidence
and reuse current snapshots rather than initiating broad probes. They cannot execute
commands, read arbitrary files or logs, access the network, capture new media, mutate
configuration or Jobs, control the body, manage processes/services/packages, or read
secrets. Future Job workspaces/files and any future process execution are separate,
separately authorized capabilities; neither is part of diagnostics.

## Command-line diagnostics

The `--diagnostics` launch mode reports both the selected robot hardware backend
and a separate snapshot of the real host platform, including available identity
and resource telemetry. A virtual robot backend does not make the host platform
snapshot simulated. See the [quick start](startup.md#quick-start) for launch
commands and [hardware selection](hardware/fusion-hat-plus.md#runtime-selection)
for backend selection rules.

The explicit `[DIAG]` and detailed `[PLATFORM]` report lines remain stable,
untimestamped structured snapshot output; surrounding runtime logs are
timestamped. See [runtime log format](run-history.md#runtime-log-format).

### Cog supervision

In `inspect_job_runtime`, Cog's work slots can include the last automatic
workload deferral and its timestamp. This is historical, not a queue.
A live Rocker row can include supervision advice matching the current
observation state. Host CPU is aggregate. Neither CPU nor ledger silence
establishes worker failure. See [Cog supervision](jobs.md#cog-supervision).
