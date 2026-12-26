# Architecture

Outbound images use two separate lifetimes. An operator episode owns an opaque
image reference and exact camera bytes only long enough to authorize its single
delivery effect. The transport copies those bytes into a bounded, short-lived
bearer store so Twilio can fetch them after the episode closes. Neither image bytes
nor bearer URLs enter model results, working memory, conversation history, or
ordinary logs. Source metadata remains independent of delivery so a future
Workspace source need not pretend to be a live observation.

## Semantic earcons

> **Earcons communicate operator-relevant semantic state transitions. They are
> not runtime activity telemetry.**

The runtime owns a bounded `EarconPlayer`, which maps five names to small,
deterministically generated local tones: `engagement` means a wake word was
heard and speech may begin; `ready` means application startup reached the
operational state; `work_started` and `work_completed` bracket one durable
autonomous JobRun; and `needs_operator` means that JobRun entered the explicit
`wait_for_operator` state. `wait_for_event`, delayed continuations, and startup
reconciliation are intentionally silent.

The application lifecycle and Job coordination authorities select their automatic
cues. Cognition may also request exactly one catalog cue through the semantic
`play_earcon(cue)` effect when configured output and the applicable operator or
autonomous action permissions are available. Cognition requests, other tool calls,
acquisitions, continuation steps, scheduler polls, heartbeats, and observations are
otherwise intentionally silent. `EarconPlayer` only performs safe named playback: it
acquires the canonical `audio.speaker` lease without waiting or retrying, holds
that exact lease through local playback, and releases it in `finally`. A busy
speaker or playback failure is logged and never changes the underlying semantic
transition.

The same immutable semantic catalog now supplies both tone generation and the
model-facing meanings, so playback and awareness cannot maintain drifting cue
lists. `inspect_self(area="earcons")` is a read-only view of that catalog and
ephemeral current-process activity. `last_attempt` records whether the newest
request was `played`, `skipped` (including unavailable output or a busy
speaker), or `failed`; `last_played` advances only after output confirms
successful playback. Runtime confirmation does not establish that a human
heard the cue. Inspection neither acquires the speaker nor emits audio.

These boundaries are intentionally distinct:

1. **Harness-selected earcons (current):** a runtime event selects a semantic
   cue and `EarconPlayer` attempts it under normal resource arbitration.
2. **Earcon awareness (current):** cognition may inspect meanings and recent
   runtime evidence through the existing read-only self-inspection acquisition.
3. **Model-selectable earcons (current):** `play_earcon` is one bounded semantic
   effect, projected only with enabled configured output. Its vocabulary and meanings
   come directly from the same catalog. A busy speaker remains a temporary skipped
   attempt rather than removing the capability.

The effect awaits one invocation-local result: `applied` means the output adapter
confirmed playback, while `skipped` identifies unavailable output or contention and
`failed` identifies output failure. Cancellation propagates after lease cleanup.
These results never prove human perception or establish the lifecycle state described
by a cue: demonstrating `ready` does not make the runtime ready, and demonstrating
`work_completed` does not complete a Task or Job. Model requests use the ordinary
one-effect operator grammar and the autonomous distinct-effect continuation grammar;
they are neither acquisitions nor a side channel around episode limits.

Earcons are deliberately lossy, immediate representations of state—not a
guaranteed notification channel. Playback never waits behind TTS, retries, or
enters a durable/in-memory backlog. If `audio.speaker` is occupied at the
transition, that cue is skipped; it is not played stale after the speaker
becomes free. This keeps fast autonomous work from accumulating delayed chimes.

## Runtime observability

`RunObservability` is the session-local authority for operational measurements. It
records completed provider usage, selected voice/perception activity, attention and
Job lifecycle counts, failures, and run timing without consulting cognition output or
scraping logs. Its snapshots are detached, serialization-safe values for a future
bounded diagnostics interface. Structured events are retained in a 200-entry in-memory
ring by default; fields, metadata item counts, and string values are bounded.

Observability never retains prompts, transcripts, response bodies, credentials, audio,
or images. Physical camera captures and model-facing visual acquisitions are separate
measurements. Instrumentation is best effort and does not participate in admission or
resource arbitration.

The optional speech path is a runtime-owned, two-turn interaction rather than
an execution backbone; see [Bounded voice conversation](voice-conversation.md).

The camera layer owns one-shot encoded capture. The visual perception layer can
interpret one transient frame on deliberate request; application orchestration
owns validation, capability projection, and autonomous request bounds. See
[`visual-perception.md`](visual-perception.md).

The runtime should keep these concerns distinct:

- **Profile:** `RobotProfile` supplies identity, personality, and runtime-facing
  configuration. Mira remains the same `mira` profile across embodiments and
  does not perform hardware discovery.
- **Platform and hardware:** the host is the physical computer running the
  runtime. Host computer/operating-system observations are distinct from the
  selected `HardwareBackend` and the specialized device capabilities that
  backend actually advertises.
- **Embodiment:** a `BodyBackend` accepts semantic body capabilities. It is
  separate from the low-level `HardwareBackend`; a future physical body may
  use a hardware backend underneath it. No body backend is composed for a
  physical host merely to simulate capabilities it does not have.
- **Sensing and perception:** sensor inputs and their interpretation.
- **Behaviour:** actions, coordination, and task-level control.
- **Cognition:** decision-making, memory, and higher-level reasoning.

This supports one profile along a deployment ladder: virtual runtime →
physical host-only Mira → Fusion HAT Mira → richer future embodiments.
Capabilities describe what the particular running instance can actually do;
the ladder is not represented by separate robot profiles.

### Responsibility continuity

[Two read-only views](responsibility-continuity.md) connect operator
publications and ordinary Job work using existing stores. Catalog reads
surface recent root paths. A Job receives its own root hints, prior outcome
and latest eligible Finding. Verify content before relying on it.

### Job-owned Workspace authority

Job Workspace access has two deliberately separate authority modes. Operator
dialogue selects an exact Job and requires explicit authorization for mutation.
Bounded Job work exposes contextual list/read/write schemas with no owner
selector; the harness derives the owner from, and revalidates, the exact current
Job/JobRun/Task/ActiveGoal binding before each operation. General autonomy gains
no Workspace capability.

Job Workspace reads are deliberately requested working context, not semantic
continuity, persistent memory, runtime/sensor evidence, or Job progress
evidence. Successful writes establish that an artifact mutation occurred, not
that its authored claims are true. Workspace artifacts and immutable terminal
JobRun results remain independently durable. Durability certifies neither truth
nor freshness.

## Runtime sessions and tasks

A runtime session is one invocation of `embodied-runtime`. Its application
lifecycle owns and coordinates runtime machinery such as the event bus, hardware
adapters, attention, cognition infrastructure, and platform monitoring.

The headless CLI lifecycle also owns a local Unix console endpoint by default.
The separately launched `console.py` owns terminal interaction, while one
runtime-side `RuntimeConsole` retains command semantics and request authority.
Accepted console commands run in runtime-owned tasks independent of attachment;
reconnect inspects their bounded transient state/results without replay. Neither
attachment nor detachment creates a runtime session or resets conversation/Job
identity. The combined `main.py --console` mode occupies the attachment slot and
retains its process-owning exit behavior. See [the console contract](console.md)
for protocol, endpoint safety, retention, and receipt boundaries.

`ApplicationStarted` remains the established lifecycle announcement after the
operational platform/power handoff. A distinct runtime-ready activation point
runs later, after platform and power monitors, voice wake listening, Job
continuation/scheduling, and the ready cue have all had their configured startup
attempts. Earlier startup already resolves hardware, body, camera, cognition,
attention, interaction transports, and durable stores. This later boundary is
therefore the narrow authority for the durable `runtime_ready` Job trigger.
An application-local guard observes it at most once; activation still passes
through ordinary Job trigger and attention authority rather than invoking
cognition from lifecycle code. It is runtime-instance readiness—not OS boot,
a schedule, or a persistent state condition—so a process restart creates a new
valid occurrence opportunity. An operator can enable a per-Job
[startup precheck](jobs.md#startup-prechecks) at admission. A recorded skip
consumes only that readiness opportunity before Run creation.

A `Task` is instead one bounded semantic unit of meaningful work. Its immutable
lifecycle snapshots move explicitly through `pending`, `running`, `paused`, and a
terminal result. That lifecycle is independent of the application lifecycle: a
Task is not physical `RuntimeState`, EventBus history, an `asyncio.Task`, or a Job.
Tasks are currently session-resident only because persistence has not been
implemented, not because their identities or semantics are session-scoped.

An optional immutable `TaskGoal` belongs to a Task and describes that bounded
work's semantic desired outcome. It is plain validated text: it has no separate
identity, session counter, runtime handle, provider state, or execution behavior.
Task lifecycle transitions preserve it unchanged. Defining either value causes no
execution or cognition wake.

```text
Task domain                         Runtime Session

Task RUNNING --------------------> Current Task binding
  |                                      |
  | TaskGoal                             +--> ActiveGoal
  |                                            |
  | pause                                      +--> attention/follow-up
  v
Task PAUSED ---------------------> Current Task binding
  |
  | TaskGoal preserved
  +-------------------------------------> no ActiveGoal
```

The lifecycle domains remain independent. The diagram describes one Task
binding. Standalone Task coordination retains a zero-or-one binding; each live
Job occurrence instead owns its exact binding in a `JobExecutionContext`.
Foreground/current Task APIs remain compatibility views, not a global limit on
Job execution. `RobotApplication.start_task()` installs a new running Task
snapshot in the standalone binding and, only when the Task has a `TaskGoal`, creates one ordinary
session-local `ActiveGoal` from that goal's description. The binding retains that
exact goal object so existing identity-based runtime coordination is preserved. A
Task with no `TaskGoal` still becomes current but creates no implicit goal from
its Task description.

`pause_task()` transitions the running snapshot to paused without releasing the
current-Task slot. It suspends the Task-owned intention by removing its exact
`ActiveGoal`, clearing its age marker, and cancelling any temporal follow-up bound
to it. `resume_task()` transitions that same Task identity back to running and,
when it has a `TaskGoal`, creates a fresh session-local `ActiveGoal`; cancelled
follow-ups are not restored. A paused Task therefore remains current but has no
active goal, and ordinary goal mutation remains unavailable.

`RobotApplication.finish_task()` permits only `completed`, `failed`, or `stopped`
according to the domain transition table, then removes the binding and its exact
`ActiveGoal`. `stop_task()` is the focused semantic stop API and delegates to that
same terminal cleanup path, from either running or paused. A paused Task must
resume before completion or failure. Application shutdown also removes volatile
ownership, but deliberately leaves either a running or paused snapshot semantically
unchanged: ending a runtime session is not Task stop.

Pause and stop are coordination boundaries, not arbitrary execution preemption.
Work may continue only while its exact Task binding is running. The generic
Task APIs do not interrupt arbitrary Python or in-flight hardware operations,
checkpoint work, or publish Task lifecycle events. Job coordination adds bounded
execution, scheduling, durable JobRun outcomes, and exact-run cancellation/join
of owned cognition tasks; these do not make Task snapshots or live execution
contexts recoverable after restart. See [Jobs](jobs.md).

## Runtime resource ownership

`RobotApplication` owns one session-local `ResourceArbiter`. It is coordination
machinery, not physical `RuntimeState`. A validated `ResourceKey` names a resource
without establishing an exhaustive taxonomy, and a semantic `ResourceOwner`
identifies the actor entitled to it. Task ownership is always derived from the
stable Task UUID (`ResourceOwner("task", <UUID>)`), never a Task snapshot's Python
identity, current position, or its session-local `ActiveGoal` ID.

```text
Task UUID -> ResourceOwner("task", UUID) -> ResourceArbiter
                                               |       |
                                            camera    body
                                               |       |
                                           Lease L1  Lease L2

pause / terminal transition / shutdown -> release Task-owned leases
resume                                -> no automatic reacquisition
```

Leases are immutable, identity-sensitive runtime handles rather than durable Task
state. Arbitration is synchronous, in-process, exclusive-only, non-blocking, and
fail-fast: it does not wait, queue, retry, preempt, steal, or implicitly reacquire
a resource already held by the same owner. Exact active handles are required for
release, so stale, fabricated, and already-released handles fail closed. The
arbiter does not claim thread or cross-process synchronization and does not choose
which actor should run next.

Pausing a Task retains current Task ownership but releases all of its leases along
with its active runtime intention. Resume creates the fresh `ActiveGoal` described
above but restores no leases. Completion, failure, and stop release Task leases
through the shared terminal cleanup path. Runtime shutdown also releases them
before dropping volatile binding ownership, without semantically stopping or
otherwise transitioning the externally held Task snapshot.

Camera frame acquisition and normal application-owned audio are physical
capabilities wired through the arbiter. One-shot captures acquire the canonical
`camera` resource under an explicit runtime or Task owner and release it
immediately after physical capture. Interpretation never holds that lease, and
contention fails without waiting or retry. Camera adapters remain unaware of
runtime arbitration. TTS responses, wake engagement cues, and speaker-affecting
TTS cleanup acquire the canonical `audio.speaker` resource as the stable semantic
owner `runtime:voice`. Acquisition is exclusive, fail-fast, and non-reentrant;
the exact lease remains held across the awaited provider operation and is released
on success, provider failure, or cancellation. Because the current TTS operation
combines hosted synthesis and playback, the lease conservatively covers both; a
split may follow only if measured contention justifies it. Providers remain
unaware of `ResourceArbiter`.

Microphone capture uses the canonical `audio.microphone` resource. A bounded
session owns it as `runtime:voice` for the whole session, including thinking,
speaking, and capture cleanup; each idle wake capture owns it as
`runtime:voice_wake` until that exact capture has joined. The cooperative
wake-to-session handoff releases the wake lease before acquiring the session
lease. `stop_listening()` coordinates an already-owned capture and does not
acquire a second lease. Capture and blocking cleanup must actually terminate
before authority is released. Voice's `_microphone_lock` remains separate
implementation/session coordination and is not replaced by semantic authority.
Acquisition remains fail-fast and non-reentrant, with no queue, priority, or
preemption; wake service retries independent attempts after a bounded backoff.
Contention does not make the configured voice capability unavailable. Providers
remain unaware of arbitration. Body and hardware-bus paths remain unintegrated.

These boundaries are intended to keep the reusable runtime independent of a
specific robot or vendor backend. Interaction and cognition implementations
may interpret runtime state and request semantic capabilities, but they do not
own authoritative physical robot state or hardware safety. The architecture
should emerge through implementation and validated needs; do not over-design
it up front.

Discrete in-process facts may be announced through the transient typed event
mechanism described in [Events](events.md). Events complement, but do not own,
authoritative runtime state and are not capability requests or data streams.
The ownership and snapshot semantics are documented in [Runtime state](state.md).
Camera acquisition is now a focused application-owned sensing resource, documented
in [Raspberry Pi CSI camera](hardware/raspberry-pi-csi-camera.md). Its encoded
frames remain transient resources rather than state or events. The implemented
boundary is camera acquisition -> future perception -> future semantic observation;
only that future semantic observation would enter state or the event mechanism.
The [local runtime console](console.md) is a projection of that state and a thin
adapter for explicit development input, not an additional state owner or observer.

Startup configuration is a separate launch-owned seam:

```text
strict TOML -> validated file values -> historical defaults + explicit CLI
            -> existing backend selection and ApplicationOptions
```

The loader neither constructs backends nor enters `RobotApplication`; application
policy remains represented by `ApplicationOptions`. Configuration is read once
before startup, and final dependency validation follows the merge. See
[Runtime startup configuration](configuration.md).

The narrow grounded cognition path is implemented as:

```text
RuntimeState / application summaries
              |
              v
  selected cognition projection
              |
operator text v
       RobotApplication -> TextCognitionBackend -> provider -> text response
```

`RobotApplication` remains the ownership boundary. It creates a fresh,
immutable, explicitly allow-listed projection immediately before each request;
that projection is not a second state owner. Phase 3 adds one explicitly
projected request-time capability with this ownership path:

```text
model orient_body request
          |
          v
runtime cognition dispatcher
          |
          v
RobotApplication.set_body_orientation()
          |
          v
BodyBackend -> authoritative RuntimeState
```

The provider adapter transports the request and runtime-produced result but
never owns a body backend or state. The application validates availability and
untrusted arguments, invokes its semantic capability, and refreshes the
authoritative projection for the final response. Context, requests, tool-call
identifiers, and responses are neither state nor events.

For cognition continuity and commitment, `RobotApplication` separately owns
current truth, current intention, and bounded history:

```text
RobotApplication
  |- RuntimeState       current authoritative truth
  |- ActiveGoal         standalone/foreground intention projection
  |- Job contexts       exact per-occurrence Task and ActiveGoal bindings
  |- WorkingMemory      bounded operator cognition history
  |- Attention          deterministic relevance gate

RuntimeState ---------\
ActiveGoal ------------\
WorkingMemory ----------> cognition request
operator request ------/
```

`WorkingMemory` is a volatile FIFO of completed cognition interactions. It is
neither part of `RuntimeState` nor EventBus history, and unrelated state changes
do not create memory turns. Each request receives a fresh current-state
projection plus a snapshot of memory that predates that request.

`ActiveGoal` is a separate volatile, immutable description of an exact runtime
commitment. Concurrent Job contexts retain independent goal identities; the
foreground projection is not authority for a sibling Job. An ActiveGoal is neither
physical truth nor conversation history. Establishing it causes no action, and actions or reflex-driven state
changes neither satisfy nor clear it. Without explicitly enabled initiative,
cognition runs only on an explicit ask.

Small deterministic [local reflexes](reflexes.md) may consume semantic events
and request semantic application capabilities. The implemented path is sensing
or semantic observation -> authoritative state and event -> reflex -> semantic
capability -> body. A reflex neither owns state nor accesses a body backend
directly, and configured reflex lifecycles belong to the application.
Reflexes and cognition remain independent even though both use the same
application-owned semantic capability; future cognition sees any pose a reflex
subsequently establishes.

With opt-in initiative, one narrow path is transition-driven:
`BodyOrientationChanged` from a local reflex -> attention gate, plus an existing
`ActiveGoal` -> optional one-shot cognition. Attention only selects semantic
events, owns the one-in-flight lifecycle, cancellation, and volatile diagnostics.
`--initiative` permits bounded read-only acquisition (`inspect_self`,
`observe_scene`, `recall_memory`, or content-filtered `inspect_run_history` when
their providers are configured) and the
single `schedule_followup` semantic effect. Independent effect permissions project
`orient_body` for a nonphysical body and/or `address_operator` when an operator
message sink is configured. Without the Phase 10 continuation opt-in, the application accepts at most one
semantic effect, even if both are offered; acquisitions have a separate budget.

For outward initiative, cognition chooses only bounded message text.
`RobotApplication` validates it and delivers an immutable
`OperatorMessage(text, source="initiative")` through a provider-neutral sink. The
configured console and SMS routes support initiative delivery. Route selection
and voice-only limits are described in [interaction routing](interactions.md). Recipient, source, routing,
and presentation remain runtime-owned. Questions do not wait for or correlate a
reply.

General autonomous responses, messages, tool results, and outcomes enter neither
WorkingMemory nor RuntimeState as conversational turns. Job work separately
persists terminal outcomes and authorized artifacts under [Job](jobs.md) rules. With explicit
`--initiative-goal-closure`, one requested effect may receive one independent
outcome evaluation using fresh reality and the same request-local goal and memory
snapshot. An applied effect may expose only `complete_goal`, guarded by same-goal
identity; a rejected effect is evaluated read-only. Without continuation, no second effect is available; retry, planning, pursuit
loops, and goal replacement remain unavailable in every mode.

Phase 10 optionally extends application orchestration—not attention or the
provider adapter—with one bounded continuation:

```text
attention -> independent Initiative A -> optional effect #1
          -> fresh runtime -> independent Continuation B -> optional distinct effect #2
          -> fresh runtime -> optional independent Outcome C -> stop
```

`--initiative-continuation` requires initiative and at least one of action or message permission. The
application snapshots WorkingMemory once, captures the exact ActiveGoal object,
and reuses both across A, B, and C while rendering fresh RuntimeState for each.
B is eligible only after an applied first effect, while running with that same
goal, and only when a different capability is freshly available. Each request
accepts at most one call; B cannot repeat A's tool. Outcome grounding contains
one or two effect results and exposes completion only if all requested effects
applied. Attention still owns event selection, one in-flight task, cancellation,
and volatile diagnostics; `RobotApplication` owns projection, validation,
execution, identity checks, and ordering. There is no planner, loop, retry,
persistent memory, or provider session.

## General semantic observations

Phase 11 projects selected authoritative events into immutable, request-local
`SemanticObservation` values before goal-directed attention runs. Reflex-sourced
body orientation changes remain enabled by `--initiative`; thermal-warning
raised/cleared transitions additionally require `--initiative-platform-attention`.
Memory-pressure transitions remain semantic observations for deterministic
consumers and health inspection but are not eligible for generic autonomous
attention. The event says what transitioned, fresh
`RuntimeState` remains authoritative, and the observation only says why this
request occurred. No observation is stored, queued, polled, or added to working
memory. `PresenceChanged` is intentionally excluded because its centering reflex
already produces the richer body transition. Phase 10 continuation and outcome
orchestration are independent of observation kind and gain no new effect tool.

## Bounded semantic self-inspection

Bounded situational facts use the single runtime-owned `inspect_self(area)`
capability described in [Bounded semantic self-inspection](self-inspection.md).
It increases request-local information, not authority, state, events, or effect
budgets.

## Bounded temporal follow-up

Phase 15 adds one app-owned `TemporalFollowupController` beside—not inside—runtime
state, goals, or memory. It owns at most one goal-identity-bound monotonic timer
and publishes a transient due event that enters normal attention. Fresh cognition
is created only when due; no old authority or provider request crosses the delay.
See [Bounded temporal follow-up](temporal-followup.md).

## Current bounded autonomy episode grammar

Phase 16 makes each accepted autonomous attention pass an explicit immutable
`AttentionEpisode`: events nominate reality for attention, episodes provide
temporary focus, goals provide continuity across episodes, runtime state provides
current truth, and effects remain explicitly bounded. An event is merely a runtime
occurrence and may be ignored; an episode is created only after existing eligibility
and admission checks accept it. A goal is a longer-lived, runtime-owned intention
with a monotonically allocated session-local identity and may span many episodes.
Runtime state remains the authoritative reconstruction of current facts, while
WorkingMemory is historical and may be stale.

An episode is not a goal. Its runtime-generated ID, deterministic concern, trigger,
and bound goal ID remain fixed until it closes as handled, no-action, stale-goal,
error, or cancelled. Current and last-completed diagnostics are retained, not an
episode history. A scheduled follow-up closes its scheduling episode and creates a
new episode when due; it neither reopens the old episode nor reserves authority.
General initiative permits one episode in flight. Job work instead has bounded
concurrent slots and exact per-occurrence goals. An operator episode may coexist
with already-running autonomous work in its separate lane. Continuity requires no
persistent provider conversation, and there is no model-controlled deliberation loop.

Semantic attention makes an initial decision. It either stops, applies semantic
**effect #1**, or attempts read-only acquisition #1. After acquisition #1, one
freshly grounded decision may stop, apply effect #1, or attempt acquisition #2.
After acquisition #2, one freshly grounded, effect-only decision may stop or apply
effect #1. An applied first effect may receive the existing one distinct effect
continuation. Optional effect-outcome evaluation follows semantic effects only;
there is intentionally no evidence-only goal-closure path and no acquisition after
the first effect.

Episodes allow two acquisition attempts (including rejected attempts),
[one conditional Job verification read](responsibility-continuity.md#one-optional-verification-read),
two semantic effects, one effect
continuation, one outcome evaluation, and zero autonomous WorkingMemory writes
per episode. General initiative remains single-flight, while Job concurrency is
configured separately. The runtime retains one session-local temporal commitment. A `TemporalFollowupDue`
starts a new episode; it never continues the scheduling episode. Acquisition
follow-up and effect continuation are separate provider requests, but only the
latter is controlled by `--initiative-continuation`. The same acquisition tool may
be used twice for different information. Cognition is instructed to keep both
attempts material to the immutable concern and bound goal; no semantic relevance
classifier is added.

Ordered acquisition outcomes are bounded to three for eligible Jobs and two otherwise. They remain request-local. They
preserve capability, status, and provenance: inspection facts are runtime-produced
and authoritative for their area, while visual descriptions are model-generated,
possibly incomplete or uncertain, and never authoritative Runtime state. Between
passes the application reconstructs current `RuntimeState`, while reusing the fixed
episode/goal identities, original observation, and episode-start WorkingMemory
snapshot. No provider conversation or model-controlled loop drives progression;
the explicit path has at most initial, post-acquisition-1, and post-acquisition-2
decisions. Operator and voice transport were outside autonomous episodes in Phase 16.2; Phase 16.3 supersedes that limitation below.

## Common bounded attention episodes

Deliberative cognition uses one runtime-local substrate:

```
CONTINUOUS RUNTIME (sensors, monitors, goal bindings, timers, reflexes)
             -> attention-worthy trigger
             -> ATTENTION EPISODE
             -> freshly grounded, bounded deliberation
             -> close
```

A shared coordinator owns the monotonically increasing runtime-local `E<n>`
namespace, operator/general-autonomous records, bounded Job episode records,
and the last completed record. Admission differs by kind:

- Operator requests serialize with other operator requests, but can overlap
  already-running general initiative or Job work.
- General autonomous initiative starts only when no autonomous or operator
  episode is active and no operator request is waiting. Ordinary transitions
  are lossy under contention; due temporal work remains boundedly pending.
- Job cognition uses `jobs.max_concurrent_work` slots (default `1`, range
  `1..256`). At capacity one it uses the single autonomous lane; above one,
  exact Job episodes can overlap each other. General initiative, active operator
  work, or an operator waiter blocks new Job admission. Existing Job work is
  not preempted by an arriving operator.

Reflex execution is outside these cognition lanes. The application retains the
operator cognition task and each context-owned Job work task. Shutdown cancels
and joins owned work before body and hardware teardown.

Operator episodes need no goal and normally have `goal_id: none`; their
intention and timing refer only to standalone state. Selecting a foreground
Job for inspection does not attach dialogue to its Goal. Job work and outcome
requests receive their own execution context's Goal identity and age, regardless
of start order. A Job cannot supply the owner of an operator follow-up.
They permit two read-only acquisitions by default (see [per-service limits](configuration.md#per-service-dialogue-and-workspace-limits)) and at most one existing operator action,
produce one final response and one WorkingMemory turn, and have no autonomous
continuation or outcome pass. Autonomous episodes remain exactly goal-bound with
two standard acquisitions and the conditional Job verification read, two effects (the second through one
continuation), one outcome evaluation, and no WorkingMemory write.

This is asyncio concurrency, not an OS thread per semantic activity. The
`ResourceArbiter` remains authoritative for exclusive microphones, speakers,
camera/body effects, and Task-derived resources. Different Jobs can execute
concurrently, while repeated activation of the same Job coalesces to its one
active occurrence. Each Job's volatile authority belongs to its exact execution
context, not the foreground compatibility projection.

## Authoritative temporal grounding

Temporal context is a fresh provider-neutral projection of the configured local
wall clock. It is reconstructed independently at every cognition boundary and
is not `RuntimeState`, WorkingMemory, an acquisition, or a model tool. Each
projection supplies an offset-aware local datetime, calendar date, weekday,
configured IANA timezone, UTC offset, and deterministic day period. The default
timezone is `UTC`; Mira's checked-in agentic configuration explicitly selects
`America/Toronto`.

Wall-clock datetime is used only for calendar and local-time cognition
grounding. `TemporalSituation` separately reconstructs monotonic relationships
around the current goal, an existing one-shot follow-up, the previous successful
operator turn, and the previous completed attention episode. WorkingMemory still
supplies recent semantic interaction content; cognition may combine that content
with recency, but the runtime does not classify or summarize recent activity.
No domain object gained timestamps, no temporal history database exists, and
the existing operator and autonomous attention bounds are unchanged.

## Job execution-context ownership

A `JobExecutionContext` is volatile, session-local state owned by the runtime. One
exact JobRun occurrence owns one context, identified by Job ID, JobRun ID, and
Task UUID. The context owns the occurrence's Task binding, Job-bound ActiveGoal
reference, continuation/readiness and wake evidence, progress, parked/runnable
state, active work task, Workspace authority identity, and Task-derived resource
owner. It is never recovered across process restarts.

A continued ordinary occurrence owns the previous [episode handoff](jobs.md#semantic-continuity)
even without a heartbeat grant. [Shared document history](jobs.md#shared-document-history)
stays on that live context and is excluded from the session audit.
Confirmed text submissions are visible only
as [bounded drafts](job-workspaces.md) during the writing episode's evaluation.
The operator can inspect a bounded session copy of the latest continuation
record after the context closes. Neither projection can restart work.

```text
                         APPLICATION
                +----------------------------+
                | shared RuntimeState        |
                | shared WorkingMemory       |
                | shared persistent memory   |
                | shared cognition backend   |
                | shared sensors/diagnostics |
                +-------------+--------------+
                              |
             +----------------+----------------+
             |                                 |
       operator lane                  Job context registry
                                             |
                              +--------------+--------------+
                              |              |              |
                           RUN A          RUN B          RUN C
                           context        context        context
                              |
                        admitted Job work
                              |
                       bounded Job episode slot
```

The registry owns exact occurrence state. Job cognition capacity is separately
bounded by `jobs.max_concurrent_work`; parked and merely runnable contexts do
not occupy a work slot. A slot is occupied while that context's asyncio cognition
task runs. The independently single-flight operator lane can overlap admitted
work without consuming a Job slot. Physical effects remain separately controlled
by `ResourceArbiter` and its exact Task-derived owner.

WorkingMemory, persistent memory, RuntimeState, platform/sensor state,
diagnostics, and the cognition backend remain shared application services—not
context fields. Each cognition episode snapshots the shared WorkingMemory at its
start boundary. A concurrent operator completion therefore does not mutate an
already-running Job episode's history, while the next Job episode sees the new
shared turn. Job work continues to use Workspace for Job-specific material and
does not append ordinary conversational turns.

Multiple eligible contexts and trigger subscribers are supported under bounded
admission. Explicit priority, fairness, preemption, and durable activation queues
remain deferred; deterministic iteration order is not a priority policy. See
[Jobs](jobs.md#session-execution-contexts) for occurrence ownership and
[configuration](configuration.md) for capacity policy.

## Keeping the harness adaptable

A more capable model should be able to use stable evidence and action
interfaces without a matching increase in runtime complexity. Test this
hypothesis against [real responsibilities](responsibility-continuity.md#engineering-priorities).

- Keep authority, isolation, physical interlocks, approvals and hard spending
  limits in deterministic controls. Never remove them in a comparison.
- Put accountability and attention expectations in agent definitions.
- Treat compensating guidance as revisable. The early briefing reminder
  addresses a stopped run that hid later deliverables. Compare with it
  removed after model upgrades. Retire it when neutral requests recover
  the same decisions and evidence without more omissions or reminders.

Prefer existing tests and temporary fixtures to new production switches.
