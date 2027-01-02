# Jobs

For the separately authorized [Cog JOB8 replay](software-handoff.md#controlled-live-replay-stage-3b), check the exact manual task and worker grant before working it.

Use `inspect_gait_candidates` for [per-controller training evidence](simulation.md#candidate-evidence)
from a single completed search in operator dialogue or within the authorized simulation Job.
See [local simulation](simulation.md) for the operator-started `job simulation start` experiment.

For an operator-installed ordinary Job connecting earlier accounts to selected
historical sources, see the [reflective continuity experiment](reflective-continuity.md).
It adds no runtime mechanism or startup Job.

This page specifies how the generic Job machinery works. For a concise gallery
of practical compositions exercised during Mira development, see [Tested Job
patterns](tested-jobs.md); those examples are not built-in Jobs.

See [Findings and deliberate search](findings.md) for reusable, provenance-bearing
claims published by completed JobRuns. Findings complement rather than replace
JobRun result reports and Job-owned Workspaces. See [bounded shared reads](job-shared-reads.md)
for opt-in historical consultation across Jobs without shared mutation authority.

See [Carry-forward Job focus](job-focus.md) for opt-in, bounded unresolved questions
projected into later occurrences of the same Job without acquisition. It is disabled
by default and grants no activation or action authority.

## Capability discovery

With Jobs enabled, `inspect_capability_catalog` is a read-only acquisition in
operator dialogue, ordinary Job work and authorized simulation work. The
restricted procedure experiment keeps its existing tool set. Discovery uses
one acquisition within the applicable budget. A catalog result describes
the **decision that requested it**. A subsequent decision can have fewer
tools, and a cache hit reuses the earlier snapshot.

| Value of `name` | Evidence returned |
| --- | --- |
| `null` | Current offers, documented conditions, known restrictions and discovery queries |
| `inventory` | Bounded feature summary and comparison baseline |
| `deployment` | [Launch identity](agent-deployment.md#launch-evidence), operator limits, hardware capabilities and selected configuration flags |
| Feature such as `procedures` or `persistent_memory` | One feature's configuration, enablement, offered tools, prerequisites and evidence |
| Exact tool such as `recall_memory` | Whether offered at lookup, known restrictions and current-episode read evidence. Argument details only for offered tools |
| `simulate_gait` | Existing [simulation contract](simulation.md#inspect-the-protocol), campaign, limits and conditional access even outside simulation work |
| `changes:` followed by the prior baseline string | Changed configured/enabled fields and a fresh baseline |

The feature inventory covers working and persistent memory, conversation
history, Job administration, procedures, workspace, scheduling, initiative,
hardware, perception, simulation and communication. Only documented mechanisms
and actual offers are described. Unknown names return `not_listed`. A null state
means unknown or conditional. In particular, use the simulation contract for
simulation policy. Hardware running and camera capture availability say nothing
about physical authority or vision inference. Communication configuration
reflects registered operator delivery destinations. The scheduler's presence
does not imply that any particular Job runs.

Use `inspect_job_catalog` in operator dialogue for per-Job procedure opt-in,
experiment flag, active/pending versions and whether the latest Run recorded
procedure supply. A null supply flag means no record. An active version may
have changed since that Run. No procedure text, feedback or mutation is exposed.
Job-work procedure status applies to the bound Job only.

Successful read evidence covers earlier acquisitions in this episode with
runtime status `ok` or `applied`. A lookup can succeed with no matching data.
Consult the original result, exact publication receipt or JobRun evidence for
outcomes. The inventory cannot establish permission, reliability, or successful
execution from an offer. Only tools offered at the **current** decision may
be requested. All existing authorization and resource checks still apply.

When offered, `inspect_self` is discoverable through the catalog overview
and the `storage` lookup. Exact inspection and text workspace lookups expose
the offered argument schema, including supported areas, modes and size limits.
Batch limits at lookup time can shrink after the lookup itself.

Operator dialogue identifies expired read offers and their first restriction.
For example, with six slots, a second acquisition may report `recall_memory`
offered. The next stage excludes it under `acquisition_stage_limit` even
though four slots remain for records and passive diagnostics. Two new pages in one batch also consume the
first two slots. A fresh episode re-evaluates the offer. A text-only
continuation cannot call tools. Full inventory is requested on demand.

For a later comparison, retain the inventory baseline with profile, scope,
time, Job identity if relevant and launch evidence in an authorized assessment.
The v1 token encodes configured/enabled pairs in fixed feature order. A change
to the order or meaning requires a format bump. Malformed and cross-scope
tokens are rejected. Input is caller-supplied, so check provenance and compare
like contexts. Compare deployment metadata separately. No history store is
created, and only the supplied state is compared. A matching token cannot
establish unchanged code, permissions, temporary restrictions or performance.

## Retained report retrieval and delivery

Storage, retrieval, and delivery are separate runtime operations. A JobRun's
`result_report` is an immutable occurrence work product; a Job Workspace artifact is
mutable, durable working material. In explicit operator dialogue, `retrieve_report`
can resolve an exact `RUN<n>`, the latest completed `JOB<n>`, or an exact
case-sensitive Job name. Report retrieval still requires a completed, failed or stopped run.
Only the resolved run is considered: a missing report does not cause a backward
search. Retrieval returns an episode-local reference to an exact snapshot and does
not turn historical authored claims into authoritative current evidence.

P1 does not project report retrieval or delivery into Job execution, scheduling,
continuations, outcome cognition, or autonomous attention. Automatic completion
routing remains deferred; `address_operator` remains the concise autonomous
notification mechanism.

Jobs are durable runtime infrastructure. Explicit operator coordination starts
an occurrence through the runtime's Task lifecycle and requests bounded work.
Configured calendar/event activation and cooperative continuation provide further
work opportunities under the rules below; no model-controlled execution loop is
created.

## Job

A **Job** is a durable responsibility with an integer catalog identity (shown
as `JOB1`), name, description, enabled flag, optional target, and timestamps.
Enabled Jobs may be explicitly started; disabled definitions remain visible but
cannot start a new run through the normal path. Neither state causes autonomous
execution, and definitions are retained.

A `JobTarget` is open-ended assignment metadata such as `body:camera`,
`agent:mira`, or `runtime:workshop-controller`. It is not proof that a reader is
eligible or authorized to execute the Job, and need not refer to attached
hardware.

> `target=None` means unassigned, not execute everywhere.

## One-time report assignments

Use `job assign` at the operator console to let the agent decide whether to
create a durable, self-contained report. For example, on either profile:

```text
job assign Write a trade-off memo comparing four 10-minute inspections with two 20-minute inspections, given a 40-minute daily limit.
```

The command waits for a decision and, if admitted, one report. Use the returned
IDs with `job show JOB<n>`, `job runs JOB<n>` and `job result RUN<n>`. The Job
shows the agent, originating console request ID and Run. Its description stores
the supplied request. The Job and report have ordinary catalog visibility.
Leave secrets out. Successful completion records a written report only.

### Authority and evidence

- This explicit command grants permission for at most one new report. Normal
  `ask`, voice, SMS and Job work receive no assignment-creation tool.
- The agent reviews the request and enabled Job names, IDs and first 240
  description characters. Review stops if more than 32 Jobs are enabled.
  The model can answer an immediate question, point to an existing Job,
  decline, or propose a short title for a distinct report. Matching depends on
  model judgment and the summary may omit relevant information. Reuse only
  points to a Job. It never launches or edits that Job.
- Only a single valid decision is accepted. The runtime checks the referenced
  Job or creates a new definition with the exact operator request. A changed
  catalog snapshot prevents admission. Neither model call offers tools. No
  scheduling, recurring work, notifications, hardware, delegated work, child
  assignments or operator Job mutation is authorized. Expiring duties and
  recurring work require separate authority. See also [finite SMS notices](#finite-sms-notices).

### Bounds and retirement

The request limit is 1,200 printable characters. Each model call has a 60-second
timeout. The decision uses operator accounting. A new report uses one ordinary
Job work slot, Task, attention episode and Run attribution, with a 4,000-character
report limit and no automatic continuation. Admission and the configured routine
budget are checked again after the decision. These limits bound calls and
accepted text. They do not guarantee a dollar ceiling on a provider request.

The store reserves the definition, pending Run and provenance atomically.
The definition starts disabled for future launches and cannot be re-enabled
or rewritten. Only the reserved Run proceeds to Task binding. Failures,
stops and interrupted restarts retain their history without automatic retry.
An identical request for the same agent, ignoring runs of whitespace, returns
the original assignment even after retirement. Changed wording or case is
a distinct request. Immediate answers, referrals and refusals create no Job.

## JobRun

A **JobRun** is one durable occurrence, with its own `RUN1` identity, Job
foreign key, status, timestamps, and optional bounded outcome/error summaries:

```text
pending -> running -> completed
                   -> failed
                   -> stopped
                   -> interrupted
pending ----------------> stopped
        ----------------> interrupted
```

Completed, failed, stopped, and interrupted runs are terminal. `interrupted`
means execution continuity was lost because the owning runtime ended; it is not
successful completion, a semantic failure outcome, or a resumable checkpoint.
Both pending and running runs may transition to interrupted, and no transition
is allowed out of interrupted. Transitions are atomic and fail closed.

## Durable Job results

A terminal JobRun may retain an optional `result_report` of at most 8,000
characters. The existing outcome or error summary remains the concise lifecycle
description; the report is a richer bounded work product or set of findings for
that one exact occurrence. Reports are written atomically with the accepted
terminal transition and cannot be appended, replaced, or attached to a
non-terminal run. Older runs naturally have no report.

Ordinary Jobs receive [investigative continuity](responsibility-continuity.md#investigative-continuity)
without setup. A completed report may end with a short, labeled read-only
suggestion for the next occurrence. It has no effect on readiness or scheduling.

These concepts remain deliberately separate:

| Concept | Role |
| --- | --- |
| Job | Durable responsibility |
| JobRun | Durable occurrence and terminal result owner |
| Task | Bounded execution authority |
| Job progress | Runtime-owned progress for the active occurrence |
| Semantic continuity | Volatile, non-authoritative context between episodes |
| JobRun result | Durable, bounded cognition work product after terminalization |
| Carry-forward focus | One opt-in historical question for future occurrences of the same Job |
| Job Workspace | Mutable durable working material owned by the Job across runs |

A result may summarize or interpret evidence, but durability does not make the
text runtime evidence. It cannot change JobRun or Task status, modify progress,
or prove an external-world effect; the existing runtime validation and evidence
remain authoritative. A JobRun result is bounded text, not a Job Workspace,
artifact, attachment, or filesystem path.

**Storage is not delivery.** Persisting or retrieving a result does not speak,
notify, route, retry, mark read, or acknowledge it. Operators may inspect exact
occurrences with `job result RUN<n>` or the newest completed occurrence
(excluding newer running, failed, and stopped runs) with `job latest-result
JOB<n>`.

During explicit operator dialogue, `inspect_job_result(selector)` is a
read-only acquisition. `RUN<n>` selects that exact occurrence in any state,
including pending, running and interrupted. `JOB<n>` selects the
newest completed occurrence. A selector may instead be an exact Job name after
surrounding whitespace is trimmed. Name comparison is case-sensitive Unicode
code-point equality: there is no substring, fuzzy, semantic, vector, or temporal
matching. Duplicate exact names return at most ten candidate Job IDs and names
as an explicit ambiguity. Pending and running runs use scope `nonterminal_job_run`.
A successful read says nothing about whether the work succeeded.

For a deferred schedule, look up the blocking run with `job result RUN<n>`
or inspect that exact ID. Check `started_at`, status, and any outcome first.
The separate `execution` object reports the trigger, selected schedule and slot
when applicable, committed counters, and any observed wait. For example, a
continuation with readiness `ready`, state `awaiting_operator` and zero steps
has no automatic steps left. Readiness alone cannot show whether work will resume.
Event waits and delays include the event type or seconds remaining.

Scope `live` uses the exact Job, Run and Task binding. The last 32 runs
finished through the runtime this session retain only trigger details and
committed counters in `finished_this_session`. An empty counter object means
no counters were committed. Null means no evidence for that field. After
eviction or restart, session scope is `unavailable`. Never infer a trigger
from a matching time. The durable outcome and any authored report remain
separate from this diagnostic snapshot.

The runtime owns the fact that a particular JobRun completed and owns its
durable identifiers, status, and timestamps. The stored summary/report is
historical cognition-authored work product and does not become fresh runtime
evidence merely because it is durable. Cognition must attribute mutable claims
to that earlier occurrence unless independent fresh evidence supports a current
claim. This differs both from bounded runtime diagnostics (BRD), which reports
current configured or recently observed runtime evidence, and persistent
memory, which stores durable semantic knowledge associated with entities.

For a comparison, `inspect_recent_job_results(job_id, limit)` reads one
numeric Job ID and one to five retained completions in a single acquisition.
For example, `{"job_id": 4, "limit": 5}` selects the newest five ordinary
completed JOB4 runs by descending Run ID, excluding procedure trials. It
includes manual, scheduled and event-triggered runs. The durable result
does not identify activation origin. For “the last five nightly reviews,”
disclose this limitation even when the current schedule is daily. Five
results do not establish five distinct nights or prove schedule coverage.

Coverage reports requested and returned counts and whether older eligible
runs exist. An existing Job with no completions returns an empty list. A
missing Job returns `not_found`. Each entry includes a RUN reference, creation,
start and finish timestamps, and prefixes of the persisted summary (500
characters) and report (1,200 characters). Each field has its original
character count and a truncation flag. Missing text and its count are null.
Cite the distinct runs, disclose shortfalls and shortened fields, and use
`inspect_job_result` for one exact full retained result when needed. Neither
tool reads Workspace files.

Both acquisitions are offered only in explicit operator dialogue when Jobs
persistence exists. Each shares the ordinary two-acquisition operator budget and
duplicate-call reuse. Both are deliberately absent from autonomous initiative,
Job work, automatic continuation, and goal-directed attention. With the separate
opt-in [shared-read policy](job-shared-reads.md), eligible Job work instead gets
`shared_inspect_job_run(selection, selector)` with explicit exact-Run versus
latest-completed semantics. Its historical content is excluded from current
Job-progress evidence; it does not change the operator tool's availability. Retrieval creates
no JobRun, memory, readiness, progress, artifact, delivery, or acknowledgement.

The existing history overview separately provides [daily recorded Job activity](run-history.md#daily-recorded-job-activity):
IDs, timestamps and deterministic counts from this configured database, without
Job-authored content. This operational metadata follows history-inspection
authority in operator and autonomous work; it neither enables shared reads nor
changes the result/Workspace permissions above. Day counts and retrieval-time
status are distinct, and recorded completion does not establish output quality.

Workspace inspection has operator and Job-owned authority paths, plus the
independent opt-in source-selecting shared-read path. In operator dialogue, exact
`JOB<n>` or exact case-sensitive Job-name selectors resolve the Job itself, so a
Workspace remains inspectable when the Job has never had a run. `workspace_list`
and `workspace_read` share the ordinary two-acquisition operator budget and are
not projected into general autonomous work. Runtime-observed file
metadata is authoritative for the retrieved storage snapshot; artifact prose is
authored non-authoritative working material, not a JobRun result, persistent
memory, progress evidence, or fresh current-world evidence. The separate
`workspace_write(job, path, mode, content)` operator effect permits one
explicitly authorized bounded create, replace, append, or complete
create-or-replace `upsert` per dialogue episode. `create` requires absence;
`replace` and `append` require presence; `upsert` is for a complete artifact
whose prior existence is unknown. In particular, durable baselines and
current-state summaries rewritten across runs can use `upsert` so cognition
avoids spending an acquisition merely to discover whether the working artifact
has already been initialized.
It is not projected into general autonomous initiative or continuation and
does not create a run or alter Tasks, progress, persistent memory, or immutable
JobRun results. There is no model-facing delete/move or `expected_version` in
this phase. See [Job Workspaces](job-workspaces.md).

In bounded Job work, contextual list/read/write schemas omit the selector. The
runtime supplies only the owner from the exact current Job/JobRun/Task/ActiveGoal
binding. Reads share two attempts plus [conditional verification](responsibility-continuity.md#one-optional-verification-read) and remain working
context, never progress evidence; writes use an existing effect opportunity and
prove only that a mutation occurred. JobRun results and Workspace artifacts can
both be produced in one occurrence, persist independently, and are never copied
or durably linked automatically.

## Runtime coordination through Task

A **Task** remains the runtime-owned bounded unit of meaningful work. Manual
start creates a pending JobRun, constructs exactly one ordinary Task and
TaskGoal, starts it through `RobotApplication.start_task()`, transitions the run
to running, and installs a read-only session-local association:

```text
Job                    durable responsibility
 |
JobRun                 durable occurrence
 |
runtime binding        volatile association
 |
Task                   bounded current work
 |
ActiveGoal/resources   existing Task-owned runtime state
```

The binding carries the full Job, current JobRun snapshot, and current Task
snapshot. It is deliberately not persisted: the Task UUID is not stored in the
Jobs database because Tasks cannot currently be recovered after restart. Task
coordination remains authoritative for goals, resources, pause/resume, and
terminal state; Jobs do not implement a parallel execution lifecycle.

Manual start creates bounded text such as `Run JOB1: Review logs` and `Complete
JOB1: Review logs`. It does not copy or truncate the potentially larger Job
description into the TaskGoal. Every occurrence, including the first, stages its own running
Task and scoped ActiveGoal before publishing its execution context. A failed
transition leaves the current foreground and sibling progress untouched.
Starting alone does **not** wake cognition, synthesize an operator event, or
invoke an LLM. Resuming creates a fresh Goal identity and age for that Task.

### Admission and standalone intentions

A standalone Goal or pending follow-up alone occupies no execution resource.
Manual Job starts, due schedules, event activations and simulation campaigns
can proceed while that intention exists. The standalone Goal and timer retain
their own identity when a Job starts or finishes. Manual start still requires
an enabled Job and a free occurrence for that Job. A running or paused
standalone Task remains exclusive, even when it has no Goal.

Before automatic activation the runtime checks cognition availability,
standalone Task ownership, operator priority, active general attention and
work capacity. Existing budget, same-Job, resource and campaign checks still
apply. Eligible events continue to coalesce, and recovery still clears a
pending power activation if a genuine conflict prevented admission.
An admitted power Job can wait for recovery. Admission alone promises no SMS.

For contention, look for `blocker_kind`, `blocker_id`, `age_s` and `release`
in the schedule or trigger log, or in campaign status under `deferred`.
Age measures the owner's lifetime on the monotonic clock, not time spent
waiting. The operator queue and records without a start marker report
`unknown`. Capacity identifies one occupying run. Any free slot permits
reconsideration. Diagnostics omit Goal text, Task descriptions and messages.

## Explicit bounded work

`job work` operates only on the current volatile JobRun association:

```text
Job
 |
JobRun
 |
Task / ActiveGoal
 |
explicit "job work"
 |
one bounded cognition/execution episode
 |
Job outcome evaluation
 |
completed | failed | continue
```

This is runtime-owned work, not operator dialogue. The exact Job ID, run ID,
name, full description, target (or `unassigned`), Task identity and description,
and bounded TaskGoal are supplied as explicit authoritative cognition context.
No synthetic operator utterance or WorkingMemory conversation turn is created.
The full Job description remains separate from the short TaskGoal.

For ordinary Jobs with workspaces, work and outcome prompts remind the model
to put a report-only deliverable in the terminal JobRun report. This is
guidance. It does not restrict write tools or guarantee persistence. Check the
stored result and actual effects. Simulation and procedure experiments retain
their existing prompts.

At outcome time, up to three current-episode document reads appear separately
from authored context. Successful local reads, range reads and shared reads
identify the Job, path, version and character coverage. A final page alone
can omit the beginning. Combine pages only with matching versions and no
gaps. Failed reads convey status only. A receipt establishes retrieval
within that scope. Attribute claims to their sources and verify any required
live state separately. Receipts confer no authority, progress credit,
completion or delivery confirmation.

When a required capability cannot become available during this occurrence
and no authorized alternative can satisfy the assignment, the model should
report failure, unfinished work and the prerequisite for another attempt.
An absent tool in one decision alone is insufficient evidence. Temporary
blockers need a concrete reason to expect recovery before retrying.
For the [built-in motor assignment](simulation.md), the runtime can establish
missing simulation authority before cognition and fail the run directly.

Job cognition uses a bounded set of independent semantic-execution slots, sized
by `jobs.max_concurrent_work`, and uses the existing bounded initiative machinery,
including its acquisition, effect, continuation, resource, and Task-owned camera
authority. Each live occurrence owns an exact `JobExecutionContext` containing
its JobRun, Task, Job-bound ActiveGoal, continuation, progress, active work task,
Workspace authority, and Task-derived resource identity. Multiple different Jobs
may execute cognition concurrently; another activation of the same Job still
coalesces to its one active occurrence. Operator cognition remains independent of
Job capacity and does not preempt already-running Job work. General autonomous
attention remains conservatively separate. `ResourceArbiter` remains authoritative
for genuinely exclusive physical and effect resources. Job work cannot use generic
`complete_goal`; its final decision instead passes through a separate
`report_job_outcome` tool and an exact Job/JobRun/Task/ActiveGoal binding check.
For model decisions, only an accepted `completed` or `failed` report delegates to the authoritative
`finish_job_run()` lifecycle path. Missing, invalid, stale, or conflicting
reports conservatively mean `continue` and do not create a durable transition.
The outcome tool accepts only a proposal during cognition. A terminal proposal
is committed only after the entire outcome request returns successfully and the
exact binding is revalidated; a provider failure or stale binding before that
commit leaves the durable run unchanged.

The `schedule_followup` capability is omitted from the initial decision,
post-acquisition decisions, and effect continuation for Job work. Other
capabilities retain their normal configuration and availability checks.
`continue` never recursively schedules another work episode and the one-shot
executor always returns to the runtime. With automatic continuation disabled
(the default), another episode occurs only after another explicit `job work`
invocation. There is no Job-owned resource authority.

## Cooperative closed-loop continuation

Phase 4 optionally gives an exact live JobRun context another bounded work
opportunity on a runtime heartbeat. Manually started, trigger-started, and
schedule-started occurrences may use this policy when configured. This is closed-loop
continuation, not Job scheduling: scheduling would decide when to start a new
JobRun, while continuation only offers another turn to the already-bound
JobRun/Task and never creates a new occurrence. A `continue` outcome arms that
context's volatile grant of `max_auto_steps`.
Each accepted heartbeat consumes one step and schedules one separately owned,
finite invocation of the same Job executor. A further `continue` yields fully
before the next heartbeat; there is no cognition-owned or recursive loop.
The automatic step is accepted, and its budget charged, only after the attention
coordinator admits the exact Job episode within the configured capacity. Operator activity or
an operator waiter prevents admission of new autonomous Job work and leaves the
grant unchanged. An autonomous Job episode that has already started is not
preempted when an operator arrives. Readiness and execution remain bound to the
exact context and the configured bounded Job work capacity.

The volatile record binds Job ID, JobRun ID, and Task UUID, and records
`armed` or `awaiting_operator`, the remaining step count, and last summary. It
does not bind the ActiveGoal, so a paused Task retains the grant and a resumed
Task can proceed using its fresh, exact Task-owned ActiveGoal. Paused Tasks,
operator activity or waiters, general autonomous initiative, and exhausted Job
capacity defer without consuming a step. Operator attention wins before automatic work starts; an
already-started finite Job episode may continue beside it.

Foreground/current Job, Task, and goal APIs remain compatibility and inspection
views rather than execution authority. Exact JobRun, Task, ActiveGoal,
continuation, progress, and Workspace authority remain context-local throughout
an asynchronous episode. Trigger activation visits enabled subscribers in
stable Job-ID order and applies ordinary admission to each. Pending activation
is scoped to the Job and trigger; explicit priority, fairness, preemption, and
durable activation queuing remain deferred.

Budget exhaustion leaves the Task and JobRun running in `awaiting_operator`;
an explicit `job work` can grant a fresh burst. A provider failure during automatic continuation
also moves to `awaiting_operator` and is not automatically retried. Terminal
Job operations clear the record.

An error while offering one context is isolated from other contexts and the
heartbeat. A failed pre-execution authority read leaves the exact parked binding,
readiness, progress, and automatic budget unchanged. A later ordinary opportunity
rechecks current authority and admission rules; stopping the Run or disabling the
Job still prevents work. The first error in each consecutive offer failure streak
is logged with a traceback. There is no immediate retry loop or retry queue, and
cancellation still terminates polling.

Continuation is session-local, volatile, bounded,
operator-fair, and non-recovering. The heartbeat neither scans durable running
rows nor discovers or starts enabled Jobs. Restart does not resume work, and
there are no execution claims, multi-runtime adoption, or persistent
continuation records.

### Continuation readiness

State-tending Jobs are validated against current runtime authority at outcome
acceptance, not against the event that originally activated the run. An enabled
`power_attention_required` trigger reads `RuntimeState.power.condition`; enabled
thermal and memory triggers read the PlatformMonitor's current hysteresis
classifications. Such a Job cannot successfully complete while any configured
authoritative condition remains active. Each condition remains independent, so
clearing thermal warning does not establish memory-pressure recovery on a Job
configured for both.

When progress depends on an independently observable recovery transition,
`wait_for_event` is preferred. `after_delay` is for cases where elapsed time itself
creates a justified reason to reassess, such as settling after an applied runtime
effect; it is not a substitute for a known recovery event. In particular, asking the
operator to connect power does not change power state and therefore requires
`wait_for_event(power_recovered)`, not `after_delay(30)` followed by asking again.
Read-only inspection and unknown effects likewise do not justify timed polling.
State-tending delayed reassessment requires an applied effect in the runtime's small
positive time-dependent-effect catalog. That catalog is currently empty because no
implemented Job-work effect changes a tended power, thermal, or memory condition;
future capabilities may opt in only with implemented and tested settling semantics.

An invalid completion, mismatched recovery event, or unjustified delay is rejected
through the outcome tool with bounded runtime-authored correction evidence. Cognition
may make one corrected proposal in the same bounded evaluation. If no valid proposal
is accepted, the fail-closed outcome parks the exact running JobRun and paused Task in
an `awaiting_operator` continuation. It schedules neither a timer nor an invented
recovery event, so an invalid completion is not terminalized, invalid polling is not
scheduled, and the active execution slot remains available to unrelated Jobs.

A continuing Job occurrence separates its non-terminal outcome from when
another bounded work episode is useful. `ready` permits work at the next
ordinary heartbeat opportunity. `after_delay` suppresses autonomous work until
a bounded delay of 1 through 86,400 seconds has elapsed on the monotonic clock;
the heartbeat may run it later, and expiry neither bypasses operator fairness
nor consumes an automatic step. `wait_for_operator` suppresses autonomous work
until the operator explicitly invokes `job work`. Unrelated operator interaction
does not resume it. Explicit work may override either waiting readiness and
receives the latest valid semantic continuity summary.

`wait_for_event` fully yields until a supported semantic runtime event occurs.
The bounded catalog contains `presence_changed`, `power_attention_required`,
`power_recovered`, `thermal_warning_raised`, `thermal_warning_cleared`,
`memory_pressure_raised`, and `memory_pressure_cleared`, mapped by the harness to
their semantic runtime events; model
output cannot name Python classes or provide predicates.
The event must arrive after the exact wait is armed. A matching event satisfies
the current wake and immediately offers continuation through the same ordinary
gate used by the heartbeat. That gate still decides whether work starts based on
the exact occurrence binding, lifecycle, Task state, authority and budget,
operator priority, attention, and active-work ownership. A waiting occurrence stays
durably `RUNNING`, but its exact volatile Job/Run/Task continuation is parked and its
Task is paused, so it does not own a Job cognition slot. An unrelated eligible Job
may use any free bounded slot. Event satisfaction
does not itself run cognition or consume budget. The periodic heartbeat remains
the fallback for reconciliation and retry after temporary contention. The
projected `present` boolean is a bounded runtime-authored fact; it establishes
reported presence only, not a person's identity, object visibility, safety, or
unrelated mutable conditions. Fresh acquisition remains necessary for facts
outside that payload.

Event satisfaction remains sticky through operator fairness, busy attention, and an
unrelated active Job. The one bounded wake is retained until the exact parked binding
can be restored; matching events coalesce rather than queue. Acceptance through
the ordinary continuation gate consumes the one wake context even if the
provider then fails. If that episode selects `wait_for_event` again, a new later
event is required. Events arriving while a bounded Job-work episode is active
are ignored rather than queued for a future wait. Explicit `job work` may
instead supersede either a satisfied or unsatisfied event wait; it receives
semantic continuity but no invented wake event.

Readiness is volatile, belongs to one exact JobRun/Task binding, and is removed
on terminal state, shutdown, or restart. A recurring schedule starts a new
occurrence; readiness only gates another episode of that same occurrence.
Events never discover or create JobRuns, and no selector, payload, subscription,
or event history is persisted.

`wait_for_operator` is reserved for new operator information or authority the runtime
cannot independently observe: an answer, decision, approval, missing parameter, or
operator-supplied fact. Physical involvement alone is not sufficient. When an
external condition is represented by a supported semantic event, use
`wait_for_event` even if the operator must cause it—for example, asking someone to
connect power uses `wait_for_event(power_recovered)`. `job work` explicitly restores
the sole parked occurrence when the execution slot is free; unrelated conversation
does not satisfy operator readiness.

Before restoration, the runtime re-reads the Job and JobRun and requires the Job to
still exist and be enabled, the Run to still exist in `running`, and every
Job/Run/Task binding and any continuation identifier to match. A transient authority
read failure leaves the exact parked context and valid grant unchanged. Definitive
rejection revokes the automatic grant without running cognition. A disabled or
missing Job leaves its known nonterminal Run's paused Task, exact identity, and
progress available for terminal administration and shutdown reconciliation. An
absent Run, mismatched durable ownership, or already-terminal durable Run permits
detaching that stale context; an immutable terminal result is not rewritten. A stale
Task binding likewise rejects execution while retaining the Run for reconciliation.
The runtime does not scan durable runs for replacement work.

Re-enabling after rejected restoration leaves retained work parked with no automatic
grant. Explicit `job work` or Task resume revalidates current authority; resume alone
does not rearm the revoked grant. Only an accepted explicit work outcome may grant
a fresh automatic budget. The old occurrence must be terminalized before another
occurrence of the same Job can start.

There is deliberately only one parked-continuation slot. If a second occurrence asks
to continue while that slot is occupied, the original parked authority is preserved
and the second occurrence becomes `failed` with the runtime-authored summary
`Continuation capacity unavailable: parked slot occupied`. `failed` is used because
the occurrence attempted bounded work but the runtime cannot safely preserve the
requested continuation; leaving it `running` would falsely imply resumable authority.

Power transitions log publication as `[POWER] event=power_attention_required
voltage_v=<v> status=published` or `[POWER] event=power_recovered voltage_v=<v>
status=published`. Job wake logs distinguish `action=matched` from
`action=retained_busy`.

### Semantic continuity

A continuing Job occurrence may carry the latest work summary into its next
bounded episode. Ordinary Jobs keep the latest handoff on their live execution
context independently of the heartbeat grant. The projection is limited to
750 characters and scoped to
the exact Job ID, JobRun ID, and Task UUID. It exists only to preserve immediate
progress context. It is not authoritative evidence about the current world or
runtime state and cannot independently establish a mutable condition or a
terminal Job outcome. It is distinct from runtime-owned `JobProgress`, which
may establish already-earned bounded progress in this occurrence. Current
acquisitions and effects remain authoritative for their current-episode facts.

Only the latest episode summary is retained, rather than a transcript or
cumulative history. Manual work and heartbeat work use the same projection;
the first episode of a manual or scheduled occurrence has none. Pause/resume may
retain it because the occurrence and Task identity remain the same, while
terminalization, a new JobRun, shutdown, or a stale binding removes or rejects
it. The summary is not persisted, recovered, regenerated, or written as a
checkpoint or planner state.

For ordinary Jobs a work decision can also see the preceding continued
episode's tool names and statuses, selected source Job and Run IDs, logical
paths, offsets, truncation and versions where returned. No raw acquisition
payloads or drafts are copied into this record. The summary can explain
unmet criteria. Missing or invalid outcomes may leave it empty. The outcome
pass excludes the prior handoff from its evidence. Existing committed progress
remains available. This record cannot arm a heartbeat or earn another step.

#### Shared document history

Ordinary work and outcome prompts can use attributed excerpts from earlier
episodes of the same live Job, JobRun and Task. This is separate from current
receipts, the handoff summary and progress bases. Only successful
`shared_workspace_read` pages qualify. No configuration change is needed.
Local reads, listings, simulations and procedure experiments are excluded.

The last six pages share one limit across all sources. Each retains at most
192 characters at each end, with absolute offsets, omitted count, source Job,
path, version and retrieval time. Combined retrieval includes current pages
and merges adjacent or overlapping half-open ranges of one version. A gap
or eviction can leave incomplete coverage. Even complete coverage can omit
decisive text in the middle. Reacquire material needed for a decision.

The filesystem store invalidates a path on publication through that store,
including when durability is uncertain. A newly observed version or length
also replaces older ranges. Out-of-process changes are not watched. Failed
shared document reads conservatively clear history. Recheck reader access,
source existence and the live binding before rendering. Stores without
publication tokens omit this context. Only a valid continuation carries it
forward. There is no restart recovery, extra read grant or persistent archive.
Treat excerpts as historical authored data. They cannot authorize action,
prove current conditions or earn progress.

#### Cross-episode evidence for ordinary Jobs

The initial request, each rebuilt request after a read (including verification)
and any post-effect work decision receive the same previous summary once when
available. The live context also retains a partial historical projection from
successful shared reads in the immediately preceding continued episode.

| Source | Fields in addition to tool and retrieval time |
| --- | --- |
| `inspect_job_catalog` | Up to 12 Job IDs with enabled state, latest Run ID and status where present, and whether more rows exist |
| `shared_inspect_job_run` | Resolved Job ID, Run ID and status |
| `inspect_recent_job_results` | Job ID, up to five recent completed Run IDs and whether more exist |

The snapshot array holds at most three whole records and 1,800 serialized
characters total, separate from the existing summary and reference manifest.
Later reads have first claim on space. Records appear in acquisition order.
Missing rows prove nothing. Job names, descriptions, report text, file bodies,
rejected arguments and other tool payloads are excluded from this projection.
Use the existing workspace version references to decide what needs another read.

New evidence takes precedence over these historical leads. Check consequential
changes against current sources. The snapshots confer no authority, progress,
extra reads or automatic continuation. Each continued episode replaces them,
even when it has none. They live only on the execution context and are excluded
from outcome evaluation, the operator audit and persistent storage. No new
setting is required. Existing shared read permissions still apply.

Reproduce the two-episode check with
`python -m unittest tests.test_job_shared_reads.SharedReadTests.test_reconciliation_prompt_retention`.
The [Stage 1 baseline](https://github.com/noog6/embodied-runtime/pull/275)
lost the summary after the initial resumed request and kept only tool and
status for the catalog. The test changes both the source Job and the index.
The older stopped Run remains identifiable as historical while the completed
Run and new file contents come from fresh reads. The outcome sees the current
write preview. This checks prompt construction. Live model judgment and
changes in repeat reads still require separate evaluation.

For retrospective review, `job result RUN<n>` and operator
`inspect_job_result` with an exact RUN selector can show
`last_continue`. The session keeps the most recent such record for each
of up to 32 runs, evicting the oldest on overflow. It includes the authored
summary and the automatic policy at the time. It is separate from the durable
result and clears at shutdown. Shared Job result inspection omits this
operator audit detail. A missing record leaves prior continuation unknown.
The runtime log retains only episode identifiers, readiness, automatic
policy and summary length in the HANDOFF event.

For unattended work, check `jobs.auto_continue` before relying on completion
over multiple episodes. The daily scheduler consumes the start slot even if
the first episode requests more work. With automatic work off, check
`job current` and the exact run result before deciding whether to issue
`job work RUN<n>`. Enabling automatic continuation applies beyond one Job.
Review all enabled responsibilities, step limits, readiness and cost first.

### Evidence-backed occurrence progress

The runtime keeps four deliberately separate answers while bounded Job work is
active:

| Concept | Question answered | Authority |
| --- | --- | --- |
| Job | What am I responsible for? | Durable definition context |
| Semantic continuity | Where did the previous model episode leave off? | Model-generated, non-authoritative context |
| Job progress | What bounded evidence-backed occurrence progress was committed? | Runtime-owned for this exact JobRun and Task |
| Readiness / wake | When is another episode useful, and what current event made it eligible? | Runtime-owned scheduling and one-shot evidence |

`JobProgress` is an immutable, volatile snapshot bound to the exact Job ID,
JobRun ID, and Task UUID. It contains at most eight counters, ordered by name.
Names must match `[a-z][a-z0-9_]{0,47}`, and values are nonnegative integers no
greater than 1,000. An occurrence starts with an empty snapshot. Cognition can
never set a value, delta, decrement, or reset: a continuing
`report_job_outcome` may propose zero or one object of this exact form:

```json
{"counter": "presence_changes_seen", "basis": "wake_event"}
```

The operation is always an increment of exactly one performed by the harness.
The supported bases are `wake_event`, `acquisition_1`, `acquisition_2`, `acquisition_3` (eligible verification evidence only),
`effect_1`, and `effect_2`. The harness deterministically accepts a basis only
when that evidence exists in the current exact episode: the wake was actually
supplied to the accepted Job episode, or the indexed acquisition/effect has an
`applied` runtime result. Rejected attempts, nonexistent indexes, earlier
episodes, semantic continuity, working memory, and model commentary cannot back
an increment. Terminal outcomes must carry no update.

The harness attests that each counter increment was backed by an accepted
current-episode runtime evidence source. Counter naming and task-level
interpretation remain cognition-owned; progress counters are occurrence-scoped
and are not general world-state assertions. This makes progress stronger than
semantic continuity without turning it into global factual memory. A current
wake remains separate evidence: committed progress can establish one earlier
step while the one-shot wake establishes the current step.

A later episode may rely on committed exact-occurrence `JobProgress` when
deciding whether the TaskGoal is already satisfied; it need not repeat the
original side effect merely to recreate current-episode evidence. The model
must interpret a counter's name and value against the Job assignment, TaskGoal,
and other current evidence: the runtime does not equate arbitrary nonzero or
unrelated counters with completion. A rejected later attempt does not erase
earlier committed progress, nor does that rejection become success evidence.

Committed progress is cross-episode occurrence evidence, not a new update
basis. Only accepted evidence in the current episode can earn another
increment. Progress does not recreate its original evidence payload, establish
unrelated current-world facts, become persistent memory, or survive restart.
Exact Job ID, JobRun ID, and Task UUID binding remains fail-closed, and terminal
state clears the snapshot.

An accepted proposal is staged during the outcome tool callback. It commits
only after the provider response finishes successfully and the exact
Job/JobRun/Task/ActiveGoal binding is revalidated. Provider failure, stale
binding, rejection, terminalization, or shutdown cannot commit speculative
progress. Provider failure after an event wake retains the existing behavior:
the wake and automatic step remain consumed, progress remains unchanged, and
continuation awaits the operator.

Progress survives manual, heartbeat, and event-driven work, readiness changes,
pause/resume of the same Task, and automatic-budget exhaustion. These events do
not add steps or refill the budget. Scheduled activation starts with an empty
snapshot and later episodes of that same occurrence use the normal rules;
schedule markers are unrelated. Terminal Job completion, failure or stop, a
new occurrence, stale association, and application shutdown remove the
live snapshot. Diagnostic copies described above cannot restore progress. Non-Job attention and operator
conversation receive no progress-writing tool and cannot mutate it.
When an outcome callback becomes stale before commit, the runtime physically
clears only the snapshot owned by that stale occurrence; it cannot clear a
replacement occurrence's progress.

This facility is counters only. It is not a generic key/value store, arbitrary
checkpoint object, planner state, transcript, event history, or semantic-memory
write.

## Daily and hourly wall-clock activation

A Job has an optional primary schedule and up to 16 independently managed
additional schedules. Existing console commands and bootstrap reconciliation
continue to manage the primary schedule. Both inspection commands show all
schedules, including expired rules and their last successful admission markers.

An enabled additional schedule can launch an enabled Job even with no
primary schedule and procedures disabled. Procedures optionally guide work
after admission. Weekly rules show ISO day numbers alongside English names
(Monday 1 through Sunday 7, including Tuesday 2 and Thursday 4).
A recorded `last_started_slot` means a run was admitted and may still be
pending. A null marker leaves admission unconfirmed. Check the exact run
for start and outcome. The latest run could have a different trigger.

```text
job schedule JOB<n>
job schedule JOB<n> daily HH:MM [--timezone ZONE]
job schedule JOB<n> hourly [--minute M] [--timezone ZONE]
job unschedule JOB<n>
job schedules JOB<n>
job schedule add JOB<n> hourly MINUTE
job schedule add JOB<n> daily HH:MM
job schedule add JOB<n> weekly WEEKDAY HH:MM
job schedule add JOB<n> monthly DAY HH:MM
job schedule add JOB<n> quarterly DAY HH:MM
job schedule add JOB<n> interval DAYS START_DATE HH:MM
job schedule enable|disable|remove SCH<n>
```

Append `--timezone ZONE` and/or `--expires YYYY-MM-DD` to any add command.
Expiry includes the named local date. The rule remains inspectable afterward.
For example, `job schedule add JOB2 weekly monday 07:00 --timezone America/Toronto --expires 2027-03-31`
adds one Monday review each week. Use full weekday names. Listings use ISO
weekday numbers, Monday = 1. Monthly and quarterly rules accept days 1–31
and skip missing dates. Quarter months are January, April, July and October.
Intervals count 1–36,500 local calendar days from an inclusive YYYY-MM-DD
anchor. Calendar rules follow daily catch-up on matching dates only.

Each schedule activates the same Job assignment. Equal due UTC instants for
enabled rules on one Job share one occurrence and consume their markers in
the same transaction. Distinct due instants can run sequentially, subject to
eligibility at each poll. Disabling retains the marker. Removing an additional
rule discards its marker and adding a new rule assigns a new ID. Removing
the primary with `job unschedule` leaves additional schedules active. Disable
the Job to stop all new scheduled admissions. Catalog `schedule` describes
the primary and `additional_schedules` appears when additional rules exist.
The scheduled Job count measures enabled configurations, including expired
rules that remain enabled.

Daily times use strict 24-hour `HH:MM`. Hourly minutes are integers from 0 through
59 and default to 0. Omitted timezone uses the application's configured timezone;
explicit zones must be valid IANA names, such as `America/Toronto`. Duplicate,
conflicting, unknown, and incomplete arguments are rejected. Inspection shows
cadence, local time or minute, timezone, enablement, and durable activation markers.
A successful setting acknowledges a persisted configuration; persistence failures
report failure. Administration and eligibility polling invoke no cognition.

Hourly means each civil hour at the configured minute in that timezone: `:45`
means 08:45, 09:45, and so on, irrespective of when the previous work finished.
It is not an elapsed 60-minute interval. Each hourly slot is identified by its
UTC instant, so repeated local times cannot collide. Non-whole-hour zones, such
as `Asia/Kathmandu`, still use the configured **local** minute.

Rollbacks can repeat more than one local hour, as in `Antarctica/Troll`. Slot
selection includes later local clock labels that already occurred before the
rollback and chooses the latest due UTC instant, even if the current local
clock reads earlier than that label.

| Situation | Hourly behavior |
| --- | --- |
| Startup/restart | Consider only the latest due slot, including the previous hour if the current hour's minute is still ahead. An unconsumed slot may start immediately. |
| Missed polls or downtime | Coalesce to the latest due slot; never replay a backlog. |
| Capacity, operator, standalone Task, or attention contention | Defer without consuming. Retry eligibility while that slot remains latest; replace it with the newer slot when one becomes due. |
| Same Job already live | Defer while its pending/running occurrence exists, including paused or parked work. A parked occurrence frees work capacity for other Jobs, but remains live for its own Job. |
| Forward wall-clock change | Consider the latest due slot at the new time, skipping intervening hours. |
| Backward wall-clock change | Admit only instants later than the durable hourly high-water mark. Previously consumed or older instants cannot replay, even after restart. |
| Failure, stop, interruption | The admitted slot remains consumed. A later slot can create a new occurrence after the Job is no longer live. Only the bounded initial provider recovery below can retry work within a live scheduled occurrence. |
| Toronto fall-back | Both instances of a repeated hour are distinct instants and may each run once. If both were missed, only the latest due one is considered. |
| Toronto spring-forward | Nonexistent local times create no slot. The last real due slot remains current until the next real slot becomes due. |

Daily behavior remains calendar based: a time is due at its exact minute or later
on that local date. A restart at 08:00 can catch up a missed 02:00 occurrence,
but never backfills older dates. `last_started_local_date` permits one scheduled
occurrence on that local date. Daily DST behavior is unchanged: a repeated hour
runs once per local date; a nonexistent daily time becomes eligible after the
clock passes the gap. Daily deduplication retains the existing last-date policy,
rather than the hourly monotonic instant policy.

Setting a primary schedule replaces the Job's previous primary configuration, including cadence,
time/minute, and timezone; it never adds another schedule. The new configuration
is eligible at the next poll. Replacement does not terminate existing work.
Daily date markers and hourly instant markers survive replacement and cadence
changes. For example, daily-to-hourly may admit the latest hourly slot if no
hourly high-water mark prevents it; hourly-to-daily still honors a previously
consumed daily date. Changing an hourly minute backwards cannot admit a slot
at or before its hourly high-water mark. Removing a primary schedule prevents future
admission from that rule and preserves Job history and live work. The hourly
high-water mark survives removal/recreation as well, preventing same-slot replay;
daily removal retains its existing behavior of removing the daily date marker.

At each lightweight opportunity, the application orders latest due slots by
scheduled instant and Job ID and admits at most one occurrence. Disabled Jobs or
schedules and Jobs with live occurrences are skipped, allowing an independent
Job to proceed. Runtime-wide blockers defer that opportunity. The store uses an
immediate SQLite transaction to revalidate the selected schedule snapshot, Job
enablement, slot eligibility, and absence of pending/running runs, then consumes
the marker and creates the pending JobRun atomically. Update, insert, and commit
failure roll back both. Scheduled, trigger, and explicit runtime admissions make
the same-Job non-overlap decision under the store's write lock. Existing Task,
goal, resource, lifecycle, capacity, and operator ownership checks still apply.

Scheduled work binds an ordinary Task, claims the existing autonomous attention
lane, and enters the existing bounded Job executor. Recurring schedules create
**new occurrences**; continuation/readiness only advances an **existing
occurrence**. A `continue` outcome uses the existing continuation policy and does
not establish a recurring schedule. Scheduler polling frequency only controls
when eligibility is checked; it changes neither cadence nor work budgets and
does not itself invoke cognition. There is no new execution loop or cognition
tool, general cron grammar, multiple schedule list, or arbitrary interval support.

### Recovery of initial scheduled work

A connection failure, timeout, rate limit or provider unavailability on the
initial cognition request before any tool attempt allows at most two more work
attempts on the same JobRun, Task and goal. The scheduler checks eligibility
after 30 seconds and then 60 seconds, using monotonic time. Each pending retry
expires after five minutes or when the original slot ceases to be current.
No work slot or attention episode stays occupied during backoff. The same Job
remains reserved. Each new attempt incurs ordinary scheduled accounting and
requires current ownership, schedule, operator availability, capacity and budget.
The scheduler offers an eligible retry before fresh schedules, with at most one
launch per poll. This recovery is independent of continuation settings.

Inspect `job result RUN<n>` for `wait_reason=scheduled_retry`, category, attempt
count, remaining delay and expiry. Explicit work takes over the pending retry.
Stopping the run or restarting the runtime prevents automatic replay. A changed
Job or schedule, expiry, exhausted retries, loss of attention at initial claim,
or an unhandled non-retryable work error ends the occurrence as failed. Check
the persisted error summary and any existing effects before starting new work.
Even a read attempt rules out replay. This policy applies only to initial
scheduled work. Event triggers, campaigns, manual calls and later continuations
keep their own failure handling.

The timer checks immediately at startup before its first poll sleep. Check
exceptions are logged and followed by the normal sleep. Shutdown stops the timer
before cancelling work. Startup reconciliation interrupts orphaned pending/running
runs before activation; it preserves both durable schedule markers and never
adopts, resumes, or retries the interrupted occurrence. Cross-runtime execution
leases and multi-body eligibility remain future work: the SQLite admission lock
does not make concurrent application startup/reconciliation safe against another
live runtime using the same store.

Post-merge operator examples (configuration only; these have not been run against
a deployment):

```text
job schedule JOB16 hourly --minute 45 --timezone America/Toronto
job schedule JOB16
job schedule JOB16 daily 12:45 --timezone America/Toronto
job unschedule JOB16
```

These examples do not change a Job's description, responsibilities, completion
criteria, acquisition/effect budgets, cognition, triggers, or carry-forward policy.
JOB4 and the nightly reviewer are outside this experiment; no deployed Job
configuration is changed by this implementation or its migration.

While a Task is paused, its JobRun remains `running`. Existing Task behavior
releases Task-owned resources and suspends its ActiveGoal; resume creates a
fresh Task-owned ActiveGoal without reacquiring resources. Completion, failure,
and stop map to matching Task and JobRun terminal statuses. Completed and
stopped summaries are outcomes; failed summaries are errors.

Task terminalization precedes durable JobRun terminalization. If persistence
then fails, the terminal Task is not restarted: the volatile binding is retained
fail-closed so the same terminal intent can be retried, while a conflicting
terminal retry is rejected. Exact Run-ID retry validates the target's retained
terminal Task snapshot, released Task activation binding, and durable ownership;
an unrelated live Run's foreground or active Task does not block or authorize it.
Retry persists the decision without replaying cognition or effects. Already-terminal
durable results remain immutable under the store's existing transition rules.

## Standing responsibilities in operator dialogue

With Jobs persistence, each operator turn starts with one compact SQLite
snapshot. It counts all configured Jobs, enabled Jobs, and enabled Jobs with
an enabled clock schedule or at least one enabled event trigger. The last
two counts can overlap. The sample contains up to six enabled Job IDs in
ascending order and names capped at 48 characters, including an ellipsis
when shortened. No descriptions, findings, reports or Workspace files are
prefetched by this summary. It is reused across the turn and refreshed on
the next request. A failed catalog read means unknown coverage.

Before committing to future work, operator dialogue is prompted to check
plausible responsibilities and distinguish the condition, activation, timing
and delivery. Reuse verified coverage, explain gaps and propose only the
uncovered portion. A standalone Goal cannot create monitoring or delivery.
This guidance adds no mandatory read, tool, permission or extra decision.
Immediate questions can still be answered directly. See the
[discovery comparison](responsibility-recognition.md).

### Optional review of operator goals

The experimental `[jobs]` setting `review_operator_goals = true` is off by
default. Enable only with a persistent Job store. When operator dialogue
requests `set_goal`, the runtime reuses the assignment planner's bounded
catalogue and tool-free decision mechanism. It sends the current operator
message (up to 1,200 characters), proposed goal and up to 32 enabled Job IDs,
names and first 240 description characters to the configured cognition
provider. This adds at most one review call with a 60-second timeout inside
the original operator episode. Check the routine allowance before and after
review. The review can incur cost even when the goal is rejected.

- A matching Job ID is a suggestion. Reject the new goal and return the
  reference with coverage unverified. No Job is started or modified.
- Decline ambiguous or partial matches and requests that require capabilities
  beyond retaining a goal. The planner's free text is discarded.
- Only an explicit standalone decision passes the original description to
  the normal lifecycle, current Task and active goal checks. No report
  assignment or notice can be authorized by the review.

A missing store, oversized input or catalogue, changed summaries, invalid
response, unknown ID, provider failure or blocked allowance prevents goal
creation. Cancellation propagates. The reviewer sees no previous turns or
activation details. Its classifications can be wrong. The original effect
consumes the turn's effect opportunity even if rejected. The final answer
can suggest another check. Direct console goal commands, Job-owned goals,
other tools (including immediate delivery) and plain text bypass this review.

Choose the evidence source to match the question.

| Question | Operator acquisition |
| --- | --- |
| Which Jobs account for recorded provider spending? | [`inspect_expenditure`](expenditure.md#asking-the-agent-about-spending) |
| What responsibilities exist and when can they run? | `inspect_job_catalog` |
| What is running or waiting right now? | `inspect_job_runtime` when diagnostics are enabled |
| How do recent completed results for one Job compare? | `inspect_recent_job_results` |
| What did a particular occurrence conclude? | `inspect_job_result` |

An idle runtime can have scheduled work. A conversation follow-up is separate
from a Job schedule. A Job and its schedule or trigger must both be enabled
for that automatic activation. A manual Job can still be enabled. Configuration
alone establishes neither successful execution nor ownership by this process.

### Catalog lookup

Both JSON fields are required. Use numeric IDs, excluding the JOB prefix.

| Request | Result |
| --- | --- |
| `{"job_id":null,"after_job_id":null}` | First page, including disabled Jobs |
| `{"job_id":null,"after_job_id":12}` | Jobs after ID 12, using the previous page's next_after_job_id |
| `{"job_id":16,"after_job_id":null}` | Exact JOB16 with its full description |

Each page returns up to 12 Jobs in ascending ID order. A null cursor in the
response means the end of this page sequence. Each read is independent.
Report partial coverage if the budget runs out before the last page.
Descriptions on pages are limited to 160 characters with a truncation flag.
Each entry includes the target, Job enablement, clock schedule with timezone,
event trigger enablement and latest Run ID and status, if any. The latest
Run may have failed or still be running. It is distinct from the latest
completed result. Treat text fields as data, never as new instructions.

The operator projection adds latest_finished_at when available and a
[workspace hint](responsibility-continuity.md#one-source-two-views) per
entry. Compare those timestamps before concluding that work stopped.

This read-only operator tool shares the configured acquisition limit (default two). It grants no
mutation or autonomous cross-Job access. The [shared read policy](job-shared-reads.md)
and the console's `jobs` and `job show JOB<n>` commands are unchanged.

For a live check, compare the console catalog with the answer to “What
recurring responsibilities do you already have?” Then ask whether a proposed
self-health check would duplicate existing work. Check for
`tool=inspect_job_catalog` in the attention trace and verify the cited
schedules against the console before acting on a recommendation.

## Catalogs, assignment, and claims

One Jobs SQLite database is one globally readable catalog. `list_jobs()` lists
the whole catalog unless its caller explicitly supplies a target filter. It
does not inspect `RobotProfile`, attached hardware, or the current process.

The console's `jobs` command shows the latest durable Run by ID for each Job,
using the same Run history as `job runs JOB<n>`, including procedure trial Runs.
The Run ID shows a `(pending)` or `(running)` suffix while the Run is nonterminal.
The UTC finish time belongs to that Run and appears once it reaches any terminal
state. Use `job show JOB<n>` to see assignment details.

> Explicit manual start in Phase 2 is not automatic target eligibility
> resolution.

An operator may deliberately start any enabled Job regardless of its target.
The runtime neither compares the target to `RobotProfile` nor infers a physical
body identity. Target metadata, including unassigned, is preserved unchanged.

Catalog visibility, execution assignment, and a runtime execution claim remain
separate concepts. Multi-process automatic execution will require an atomic
claim or lease with a runtime identity. There is still no `claimed_by` column.

## Persistence, shutdown, and restart

Jobs use their own `SQLiteJobStore`, schema version 13, normally in
`data/jobs.sqlite3`. They are independent of persistent memory and Tasks. Jobs
and memory can each be enabled or disabled independently.

```toml
[jobs]
enabled = true
database_path = "data/jobs.sqlite3"
auto_continue = true
heartbeat_seconds = 30
max_auto_steps = 3
```

`interrupted` is a terminal JobRun state distinct from `completed`, `failed`,
and the policy-driven `stopped` state. It records loss of execution continuity;
it is neither successful work nor a promise that work can be resumed. An
interrupted occurrence has `finished_at`, needs no result report, remains
visible in JobRun history, and is excluded from latest-completed-result lookup.

Shutdown first stops the continuation heartbeat, cancels and joins in-flight
Job work, and clears continuation. Each known durable occurrence still in
`pending` or `running` after that quiescence, including retained work whose
restoration was rejected, is marked `interrupted`
without cognition, a result report, or a model-authored summary. It then
releases the current Task's volatile ActiveGoal and resources and clears both
Task and JobRun bindings before closing the store. A legitimate terminal result
persisted while work was quiescing is not overwritten.

At startup, before scheduled activation, continuation processing,
`ApplicationStarted`, or normal execution, the store atomically changes every
stale durable `pending` or `running` occurrence to `interrupted`. This creates no
Task, ActiveGoal, continuation, or automatic work and does not resume or retry
the old occurrence. For this crash-reconciliation case, `finished_at` is the
time the new process detected and durably reconciled the orphan, not an inferred
crash time. Startup fails closed if the transaction cannot complete.

The reconciliation preserves Job definitions, schedules, daily
`last_started_local_date`, and hourly `last_started_slot`. Consequently, an
interrupted scheduled occurrence is not recreated in its consumed daily date or
hourly slot; a later eligible slot can start normally.
Durable Workspace artifacts published before interruption survive independently,
but their existence does not turn the interrupted JobRun into completed work.
Automatic JobRun recovery is not implemented.
The opt-in procedure experiment has separate bounded trial coordination: it may
allocate fresh isolated attempts for remaining cases, with new Run IDs charged
to the pinned trial budget. It never restores an interrupted Task/Run. See
[Job procedure comparisons](job-procedures.md#bounded-activepending-comparison).

The console inspection commands are `jobs`, `job show JOB<n>`, `job runs
JOB<n>`, `job files JOB<n> [directory]`, and `job file JOB<n> <logical-path>
[offset_chars]`. Definition commands are `job add`, `job update`, `job enable`,
and `job disable`. `job update JOB<n> [--title <text>] [--description <text>]`
changes the durable responsibility definition in place for future occurrences.
Supply either option or both in either order. The title is stored as the Job's
name and must contain non-whitespace text. Use `--description ""` to clear the
description. When both options are supplied, the changes are validated together
and written atomically. The Job keeps its ID, assignment, enabled state, schedule,
triggers, history, Workspace, and focus and procedure settings. Changes to the
title or description participate in the existing definition fingerprint.
Wait until the Job's active occurrence is terminal before updating it.
Runtime coordination commands are `job start`, asynchronous `job work`, `job
current`, `job complete`, `job fail`, and `job stop`. Terminal commands accept
an exact `RUN<n>` selector; selector-less compatibility is allowed only when one
live occurrence is unambiguous. Exact control cancels and joins that Run's active
cognition before terminalizing its Task and durable result. Disabling a Job
prevents future activation but deliberately does not stop an already-live Run.
Rejected restoration retains a known nonterminal Run for exact terminal control;
it does not silently stop it or discard its last usable owner.
Exact stop, complete, and fail decisions may also terminalize a parked Run; the
runtime does not start autonomous cognition merely to apply that operator decision.

It does not mark the durable run failed; process shutdown or later startup
reconciliation marks an unfinished occurrence `interrupted`. Cron, new-Job
scheduling, Job-owned resources, unbounded retries, body/runtime registries,
target matching, distributed coordination, claims, and restart recovery remain
future work.

Each durable Job also owns one durable contained text Workspace shared across
its occurrences. It remains separate from immutable JobRun result reports and
from all volatile coordination state. See [Job Workspaces](job-workspaces.md).

## Event-triggered responsibilities

A `JobTrigger` is durable configuration from a bounded runtime-owned catalog,
separate from the unchanged daily `JobSchedule`. Supported triggers are
`power_attention_required`, `thermal_warning_raised`,
`memory_pressure_raised`, and the lifecycle occurrence `runtime_ready`;
operators configure one with `job trigger JOB<n> <event_type>` and remove it
with `job untrigger`. A matching event starts the ordinary JobRun → Task →
attention lifecycle only for an enabled Job.

For example, `job trigger JOB13 runtime_ready` durably binds that Job to the
readiness of a future runtime instance. `runtime_ready` occurs once after a
successful application startup has completed its configured service attempts
and normal controllers are usable. It describes the current composed runtime
and embodiment, not an OS boot, recurring schedule, or state-tending condition.
It uses the same trigger admission, attention arbitration, bounded work, and
result persistence as every other Job occurrence. A process restart creates a
new runtime instance and therefore may legitimately create another occurrence.

Several Jobs may own enabled bindings for the same event type. One event is
offered independently to those subscribers in ascending Job ID order, and one
subscriber's ineligibility or activation failure does not suppress the others.
A raised semantic event may simultaneously satisfy existing continuation
readiness and offer new trigger activation to subscribed Jobs. Same-Job
active-occurrence coalescing prevents that dual use from creating a duplicate Run.
Multiple trigger types may point to the same durable responsibility. Only one active
occurrence of that Job is admitted regardless of which configured trigger fires.
Further matching events coalesce rather than forming a queue. Runtime readiness
also has an application-lifetime observation guard, so accidental duplicate
delivery cannot create another startup occurrence. If coordination is
busy, including while operator attention is active or waiting, the application
retains one volatile pending bit per `(job_id, trigger_type)` subscription and
retries it at the next lightweight Job activation opportunity. Repeated events
coalesce, so this is bounded by configured subscriptions rather than raw events.
Capacity admits as many initial episodes as the existing Job work slots allow.
Pending state is discarded on shutdown, trigger removal, or Job disablement and
never stores event history or payloads. If its continuation is waiting for that
semantic event, the same run wakes. `wait_for_event` supports
`presence_changed`, `power_attention_required`, `power_recovered`,
`thermal_warning_raised`, `thermal_warning_cleared`, `memory_pressure_raised`,
and `memory_pressure_cleared`. A wake
payload proves only the named transition and bounded transition value. Cognition
must consult current `RuntimeState` or acquire fresh evidence for other facts.
For power specifically, `PowerRecovered` discards a pending attention activation,
and admission rechecks authoritative `PowerState.condition` so resolved historical
transitions cannot start cognition later.
Thermal and memory-pressure admission follows the same fail-closed rule: a deferred
activation is admitted only while the `PlatformMonitor`'s current hysteretic condition
remains active. Cleared events proactively discard pending bits, while this current-state
check also protects retry ordering without treating the earlier event payload as authority.

Once normal event and attention coordination is ready, startup takes a fresh platform
snapshot, installs it as current `RuntimeState`, and re-establishes the monitor baseline
from that same observation. Earlier initialization-time samples are diagnostics, not
semantic transition history. The monitor publishes at most one semantic raised event
for each condition active at this operational handoff. Its retained hysteresis state
prevents the first periodic sample from publishing the same transition again. Normal
handoff conditions publish nothing, and simultaneous health conditions still pass
through ordinary per-Job active-occurrence coalescing rather than creating a backlog.

The complete boundary is: a sensor measurement is cheaply classified into
authoritative `PowerState`; a semantic transition event selects configured Job
authority; a new JobRun performs bounded cognition; and a later event may wake
that same run. Interrupted runs are never resurrected. Startup attention creates
a new occurrence when the condition remains unresolved.

The Jobs database schema version is 15. Back up the Jobs database before
upgrading. Older runtimes reject schema 15. Rollback requires a compatible
database copy. Version 15 adds a calendar table and index transactionally,
preserving primary schedules and activation markers. Additional rules affect
definition identity only when present. Version 14 added trial request data. Version 13 transactionally adds bounded
procedure-comparison and attempt records without changing existing Jobs, Runs,
schedules or procedure selection. Opening a version-4 database transactionally
adds the trigger table; opening version 5 expands its bounded event-type constraint.
Opening version 7 removes the former globally unique enabled-event index without
rewriting or deleting trigger rows. All migrations preserve Jobs, JobRuns,
schedules, result reports, and trigger rows. Version 11 extends the single
schedule configuration with daily/hourly cadence and hourly minute and adds a
per-Job hourly activation high-water mark. Existing schedules migrate as daily,
with their date markers intact. IDs, results, Findings, triggers, and focus are
preserved; migration performs no activation. Unchanged daily schedules keep
their legacy focus identity. Hourly cadence, minute, timezone, and schedule
enablement participate in definition identity; activation markers do not.

### Startup prechecks

By default every eligible `runtime_ready` activation still runs. For a Job
whose purpose is to review runtime declarations, an operator can allow reuse
of a recent review across rapid restarts. For example, after confirming that
JOB15 has an enabled readiness trigger and an appropriate assignment, use
the local console.

```text
job show JOB15
job trigger JOB15
job precheck JOB15 30
```

The first eligible start **after** configuration runs the full Job. Once it
finishes, inspect `job precheck JOB15` for the baseline Run and UTC time.
Restart within 30 minutes without changing the setup. Look for
`activation=skipped reason=unchanged` and an incremented skip count.
Compare `cost session` and `job runs JOB15` between starts. A skip consumes the
readiness offer without creating a JobRun, Task, attention episode, provider
request or result. Provider preparation and unrelated work can still cost money.

- The window accepts 1–1440 minutes. Setting it again starts fresh. Use
  `job precheck JOB15 off` to restore unconditional readiness activation.
  Removing the trigger deletes its policy. There is no agent configuration tool.
- The window begins at the last qualifying completion. Skips never extend
  it. Expiry forces a review on the next eligible startup. It does not schedule
  work on a continuously running host. Manual starts, clock schedules and
  power, thermal and memory triggers keep their ordinary behaviour.
- Reuse requires the latest Run to be the same completed, single-episode
  readiness review. Failed, interrupted, continued or intervening Runs
  prevent reuse. Busy subscribers pass through ordinary coordination before
  the check.
- A Job with carry-forward enabled can reuse a review when there is no
  focus or the same blocked focus remains applicable. Open questions
  (`open_focus`) and dedicated procedure experiments (`procedure_experiment`)
  always require review. A blocked question stays blocked. Inspection and
  skipping leave its source, version and age intact.
- The digest includes applicable focus contents and provenance, active and
  pending procedures, and their Job definition identity when enabled.
  Snapshot times and computed ages are excluded. Replacing a blocker or
  activating a different procedure forces review (`declarations_changed`).
  Changes during the review prevent it from seeding a skip. A definition
  mismatch or unavailable guidance prevents reuse.
- The runtime compares the Job definition, startup prompt, effective diagnostic
  configuration, platform identity, hardware and body capabilities, model and
  route declarations, voice and camera availability and power condition.
  It requires a match before and after a review. The Jobs database stores a
  digest, policy generation, baseline reference and time, most recent decision
  and skip count. It stores no additional prompt text or sensor captures.
- Active platform warnings, missing expected power evidence, degraded cognition
  preparation, observed runtime failure counters, clock rollback before the
  baseline or an unreadable check force ordinary review. A skip must be recorded
  successfully. An unrelated failure in Job persistence can still prevent work.

Both configuration and inspection show an **If offered now** preview.
For example, `Full review (no_baseline, blocked focus v2)` means the next
eligible start can establish a baseline. `Skip (unchanged, blocked focus v2)`
means the same inputs would permit a skip now. The preview does not consume
an offer or update the last decision. Actual startup conditions can differ.
Inspect with `job precheck JOB15` alone to avoid resetting the window.
Older fingerprints require one fresh review after this update.

This comparison establishes only that selected declarations match. It cannot
verify delivery, detect all faults from a prior process, inspect changed room
conditions, or detect every code, credential or external service change. Use
fresh checks for those questions. Leave prechecks disabled for responsibilities
that require fresh observations on every start.


## Session execution contexts

Every live occurrence is represented by one runtime-owned
`JobExecutionContext`. Its stable identity is the exact `(job_id, run_id,
task_uuid)` tuple; a context is never rebound to a later run of the same Job.
It owns volatile execution authority: the Task/TaskGoal and Job ActiveGoal
relationship, continuation and readiness/wake state, progress, active asyncio
work task, parked/runnable state, Workspace scope, and Task resource-owner
identity. Terminalization removes only that occurrence's context; shutdown
cancels and joins context-owned tasks, interrupts durable running JobRuns under
the existing policy, releases Task resources, and clears the volatile registry.

`current_job_run`, `current_task`, `active_goal`, `job current`, and runtime
inspection remain compatibility projections of the foreground context (or the
sole parked occurrence where existing behavior requires it). They are views,
not independent mutable owners. A parked context retains the exact paused Task
and continuation but owns no active attention episode, provider request, or
physical-resource lease.

Within Job work, ordinary acquisition and effect projection validates the exact
context's running Task/ActiveGoal binding. It does not depend on a global goal
left by another Job: completing or parking that other occurrence must not remove
inspection tools from valid work. Conversely, a stopping, parked, terminal or stale
context cannot borrow a sibling's Goal to obtain tools. Existing initiative
permissions, episode budgets and capability-specific execution checks still apply.

The context registry is the authority for bounded Phase-3A Job-vs-Job cognition
concurrency. Runnable and parked contexts consume no work slot until their exact
asyncio cognition task starts. The operator lane remains independent, while
general autonomous initiative remains conservative and separate. Shared
WorkingMemory and persistent memory remain application-level sources; contexts
neither contain nor create private conversation histories or semantic-memory
stores. Workspace authority remains captured from the exact Job context for each
bounded cognition episode. Phase 3B-2 priority, fairness, preemption, and durable
activation queuing remain deferred; subscriber ordering is deterministic admission
iteration, not priority.

## Request provenance

With conversation history enabled, an explicit console `job add` interaction links
its request reference to the created definition; `job start` links a distinct
request to the exact newly created JobRun. Later scheduled or triggered occurrences
are never inferred to belong to the definition-creation request. Operator cognition's
`discover_requests` can find older interactions by explicit Job/Run links or bounded
pagination, and console Job responses print their request references. `inspect_request`
can follow these durable links to exact status and retained-result selectors, including after restart. Reports remain in the Jobs database. Missing or
interrupted work is not resumed, and links grant no new authority. See
[conversation continuity](conversation-history.md) for identity, retention, storage
failure limits, and the bounded operator-only inspection tools.

## Opt-in procedure learning

Private bounded methods and the explicit disabled, unscheduled experimental Job
are documented in [Job procedures](job-procedures.md). Schema 12 adds default-off
procedure policy and bounded per-Run snapshots without changing existing Jobs.
Schema 13 adds opt-in paired comparisons and explicit console approval; ordinary
selection still captures only the incumbent.

### Vision-independent startup reviews

By default, a vision failure can prevent reuse of any startup review.
Health counter failures appear as specific reasons such as
`health_vision_failures` in the preview and baseline warning logs.
For a Job whose assignment is independent of visual observations, an
operator can exclude just the vision failure counter from both checks.

```text
job precheck JOB15 30 --ignore-vision-failures
job precheck JOB15
```

The exception applies to all vision interpretation failures, even those
from the Job itself. Use it only after checking the assignment. Camera
capture failures, changed capabilities, provider failures in cognition,
platform warnings and all other checks still apply. The setting survives
restart. Existing policies retain their previous behaviour. Setting the
minutes again without the flag restores strict checks and resets the baseline.
This option never bypasses an expenditure limit or changes the failure record.

### Reviewing a trial cadence

The Job catalog includes the primary last-started date or slot when recorded, plus a
last-started slot for each additional rule. Missing or null markers do not prove the
absence of manual work. Compare the scheduled opportunities with actual
JobRun outcomes, costs and changes in evidence before recommending renewal.
A start marker does not certify completion. The operator retains scheduling
authority. See the [Mira development trial](mira-development.md).

## Finite SMS notices

An operator can attach a future SMS to an enabled ordinary Job in the local
runtime console. Check the Job ID first. These examples assume Mira's JOB11
has the power attention trigger and Cog's JOB3 is the intended Job.

```text
job notify JOB11 power_attention_required sms each 24
job notify JOB11 power_recovered sms once 24
job notices JOB11
job unnotify N1
job notify JOB3 completed sms once 48
```

Use the returned notice ID for cancellation. The final argument is the lifetime
in whole hours (1–168), starting at registration. Registration records the
console source, including the request ID when available. It neither starts a
Job nor changes its triggers, schedule, Goals or operator assistance policy.

- Power notices require battery monitoring and an enabled power attention
  trigger. They follow monitor transitions using the configured attention and
  recovery thresholds. An already observed low condition at registration
  does not cause an immediate SMS. A fresh reading before submission can
  suppress a stale alert. Recovery requires prior attention.
- `completed` matches a newly completed JobRun, including a manual run.
  A completed inventory review need not mean that the inventory is finished.
  A completed simulation does not establish a gait improvement.
- `once` consumes the notice at the first claimed submission. `each` allows
  one submission per matching event until expiry. See [Cog supervision](#cog-supervision).
  Repeating the same active command preserves the original expiry. Cancel
  before changing it. Each agent can have 16 active notices, one per power
  condition across Jobs and one notice per Job for each other condition.
- Disabling, retargeting or changing the Job name or description revokes
  active notices. Disabling or removing its power trigger revokes power
  notices. Cancellation leaves the parent Job intact and cannot recall a
  submission already in flight.

The runtime requires a writable Job store, enabled initiative messages and
the configured operator SMS route as the selected notification sink. There
is no arbitrary recipient, free-form payload or fallback channel. Exact Job
catalog inspection exposes active notices and eligible conditions. Model
dialogue and Goal creation cannot authorize delivery. The bound Job sees
active and recent consumed notices to help avoid duplicate outreach.
Independent operator assistance messages remain possible.

`job notices` lists up to ten notices, active first, with up to three recent
receipts per notice. Registration alone proves no delivery. `accepted` means
the SMS sink returned successfully. Handset receipt remains unknown.
`submission_unconfirmed` means an attempt was claimed and its outcome is
uncertain. The runtime never replays these attempts. Pending work interrupted
by restart is marked interrupted. A suppressed, superseded, unverified,
unavailable or busy occurrence is skipped without consuming a one-shot.
This is best effort with up to 16 concurrent submissions, no historical
backfill and no guarantee of observing events during downtime.

## Cog supervision

Only Cog uses these admission rules. Prefix an ordinary Job description with
the exact first token `[compute]` to mark costly automatic work. This label
only restricts execution. Untagged ordinary work keeps the existing checks.
Recognized manual motor orders cannot start from the scheduler or triggers.
Automatic campaign claims also check capacity. Operator actions keep their
existing permissions.

Before starting a tagged schedule, trigger, scheduled retry or automatic
continuation, defer for another active compute episode, live experiment,
platform memory or thermal warning, under 2 GiB available memory or one-minute
load at least the process CPU count. Unknown CPU count, memory or load and
snapshots older than the greater of 90 seconds or two monitor intervals
also defer compute. Recheck at the next eligible opportunity. No extra retry,
slot, schedule catch-up or deadline extension is granted. Ordinary work can
pass a deferred schedule. Existing expiry and coalescing rules still apply.

The scheduler checks live PO-0008 progress each poll. For optional SMS use
the operator console with the actual Rocker Job ID, for example
`job notify JOB21 rocker_watch sms each 12`. Use `job notices JOB21` to check
receipts and `job unnotify N1` with the actual notice ID to cancel.
The first observed quarter reached and subsequent crossings at 25, 50 and
75 percent are provisional. A jump emits only the latest milestone.
A quiet ledger (five minutes) or stale sample (over 30 seconds) must persist
for at least another minute of polling before alerting. Each condition is
limited to one submission per notice, Run and Task. Missing authority or
missing readings produce no SMS. Use the separate completed notice for Job
completion. Power-trigger changes only revoke power notices.
Once the worker replies, live monitoring and queued alerts stop even if
assessment is still underway. A reply alone does not establish success.

No worker control, termination, restart, resubmission or new experiment
authority is delegated. A quiet ledger can reflect buffering or slow trials.
