# OpenAI text cognition setup

See [cache diagnostics](cache-diagnostics.md) for default prompt ordering, Responses cache controls and usage measurements.

## Retained report tools

Explicit operator cognition may receive the read-only `retrieve_report` tool when
Jobs persistence is available. Its schema accepts `source_kind` (`job_run_result` or
`workspace_artifact`), an exact `selector`, and a nullable logical Workspace
`path` (`null` for JobRun results). A successful bounded retrieval exposes exact content and metadata plus an
opaque, request-local `report_ref`; this historical authored material is not fresh
runtime evidence.

When a runtime-authorized destination exists, operator cognition also receives
`deliver_report`, whose only arguments are `report_ref` and the destination enum.
The report body is deliberately absent from the effect schema: cognition cannot
reconstruct, transform, or substitute it. These tools are not projected into
autonomous attention, bounded Job work, continuation, or outcome cognition.

OpenAI Responses support is optional; the ordinary runtime needs neither the
SDK nor an API key. Install the project with only this optional integration:

```sh
python -m pip install -e '.[openai]'
```

`OPENAI_API_KEY` remains the runtime's application-facing authentication
interface. Do not commit it or put it in source or command-line arguments. See
[Secrets and API keys](secrets.md) for the recommended Raspberry Pi and local
development storage and delivery procedure. Backend and model selection are
separate runtime concepts, expressed in the preferred configuration as:

```toml
[runtime]
cognition = "openai-responses"

[cognition]
model = "gpt-5.6-luna"
```

The `openai-responses` backend retains its existing SDK settings and
`previous_response_id` continuation. The alternative `openai-compatible` backend
uses request-local Chat Completions messages; see
[Compatible cognition and OpenRouter](cognition-compatible.md). OpenAI resolution order is
`--cognition-model`, `cognition.model`, the backward-compatible `OPENAI_MODEL`,
then the built-in `gpt-5.6-luna` default. A model without an explicit pricing
entry can still be used, but its estimated monetary cost is `unavailable`; raw
usage remains recorded. Selecting a model does not guarantee it supports the
tool or image behavior Mira requires. Start the local console with:

```sh
python main.py --cognition openai-responses --console
```

Add `--initiative` for bounded goal-directed initiative. It may provide up to two
read-only `inspect_self`, `observe_scene`, `recall_memory`, or
`inspect_run_history` acquisition where available, plus
the single bounded `schedule_followup` semantic effect. Historically initiative
used exactly `tools=()`; that description is no longer current.
`--initiative-actions` independently offers `orient_body` on a nonphysical body.
`--initiative-messages` offers the transport-neutral
`address_operator(message)` capability with a configured console or SMS delivery
route; headless SMS operation is supported. A statement or question is delivered once and never waits for
a reply. With both permissions the adapter may receive both definitions, while
`RobotApplication` independently enforces at most one semantic effect without
continuation, separately from the two acquisition attempts.

`--initiative-goal-closure` requires only initiative; scheduling supplies the
base policy's semantic effect without action or message permission. One actually
requested effect receives one independent outcome evaluation
using fresh Runtime context, the same captured ActiveGoal and WorkingMemory
snapshot, the original stimulus, and the runtime-produced result. An applied
effect may expose only argument-free `complete_goal`; rejection is read-only.
Same-goal identity is rechecked before evaluation and completion. Outgoing text
is not WorkingMemory, RuntimeState, persistent history, or reply-correlation
state. No autonomous cancellation, replacement, unbounded effect sequence, or wait for
a human is exposed. `previous_response_id` remains confined to a single tool
continuation and is never carried forward.

One independent request can be made without shell quoting:

```text
mira> ask Reply with exactly: cognition online
```

Immediately before each request, `RobotApplication` adds selected current
grounding to the provider instructions: profile identity, lifecycle, the latest
runtime-owned platform snapshot, hardware and body summaries plus authoritative
orientation, semantic presence, and camera resource metadata. An optional
startup prompt remains a separate operator-instruction section. The application,
not the OpenAI adapter, selects and renders this context. Camera metadata
indicates resource availability only: cognition cannot capture, access, or see
images unless image data is explicitly supplied. No frame is captured or sent.

The application also explicitly renders up to six prior completed cognition
interactions as a separate working-memory section. This session-local FIFO is
bounded and volatile; historical text is quoted as data, while the current
operator request, operator instructions, and fresh Runtime context have
precedence. Clearing WorkingMemory or restarting removes this volatile FIFO. When configured,
[conversation history](conversation-history.md) supplies separate durable continuity,
and [persistent memory](persistent-memory.md) supports bounded deliberate recall
and admission; neither is a retained provider session.
The provider still has no cross-request conversation or retained session.
Each retained turn carries its application-captured completion time. A small
bounded observation projection separately retains acquisition/sample time for
time-sensitive evidence such as battery voltage; completion and observation
times are explicitly different facts, and no complete runtime snapshot is kept.
At most three observations with at most sixteen facts each are retained per turn;
observation metadata and values have fixed character limits and are deterministically
truncated. All observation strings are JSON-quoted when rendered as historical data.

Each ask also receives the current application-owned `ActiveGoal`, separately
rendered from Runtime context and Working memory. The provider has no goal,
task, or conversation store. Provider-neutral `set_goal` and `resolve_goal`
calls use the existing bounded runtime dispatcher; the OpenAI adapter remains
transport-only. A goal transition is re-grounded for the final response but
starts no autonomous cognition or action.

Responses function calling projects request-time semantic capabilities.
`orient_body` is offered only when the current body supports orientation and is
nonphysical; independently, `set_goal` is offered with no active goal and
`resolve_goal` with an active goal. The adapter offers strict numeric
`yaw_degrees` and `pitch_degrees` arguments, automatic tool choice, and disabled
parallel calls.
It transports at most one request to the runtime-owned dispatcher, which
validates untrusted arguments and invokes
`RobotApplication.set_body_orientation()`. The provider never receives a body
backend or mutable state. Physical body actuation is deliberately unavailable.

When the expenditure ledger is available, operator dialogue can request
[bounded spending summaries](expenditure.md#asking-the-agent-about-spending)
through the read-only `inspect_expenditure` acquisition.

When Jobs persistence is configured, explicit operator dialogue includes a
[standing responsibilities summary](jobs.md#standing-responsibilities-in-operator-dialogue)
and the read-only `inspect_job_catalog` tool for schedules and definitions.
For historical evidence it also projects
`inspect_job_result(selector)`. This read-only acquisition retrieves one exact
terminal `RUN<n>`, the latest completed occurrence for `JOB<n>`, or a uniquely
resolved exact case-sensitive Job name. Its Job/JobRun identity, status, and
timestamps are runtime-owned durable metadata; its summary and report are
historical cognition-authored work product, not fresh current evidence or
persistent memory. For comparisons, `inspect_recent_job_results(job_id, limit)`
returns up to five [completed results](jobs.md) with explicit coverage and
per-field truncation flags in one acquisition. Manual runs count. Both tools
share the operator budget (two acquisitions by default) and are excluded from
autonomous attention and bounded Job work.

### Operator acquisition requests

When the runtime records an operator acquisition and another decision stage
remains, the executor sets `runtime_will_follow_up` on its local result. The
adapter ends that stage without requesting intermediate prose. The next stage
receives the original question, refreshed grounding, ordered evidence and the
remaining permitted tools in a fresh request. The flag stays local. Only the
final answer enters conversation history. Rejected reads carry their rejection
forward and repeated reads reuse the same evidence.

A text answer after zero, one or two distinct reads normally takes one, two
or three provider requests respectively, excluding prewarm. With an operator
acquisition limit of N, at most N distinct attempts can run, including individual
read failures. Workspace batch syntax failures consume a decision
before any acquisition starts. The loop permits N + 1 read decisions
and reserves a final decision for an answer or one permitted effect. It ends
early on an answer or effect. Once either bound is reached, all acquisition
tools are removed. A cache hit reuses evidence without another I/O operation
or evidence entry. Further hits consume the remaining read decisions.
Each hit adds the reused acquisition ordinal and remaining read decisions
to the next prompt. Repeated hits on one ordinal trigger a redirect to
missing evidence. A [workspace batch](job-workspaces.md) can spend several
remaining acquisition slots in a single decision. Each page appears in
the same ordered evidence as an individual read.

Only an unpublished workspace draft rejected for character length permits
one extra correction decision. It offers only the original write capability,
checks destination and mode, and carries the evidence forward. At the maximum
setting this permits nine runtime decisions including correction.

For example, a listing, four different reads, a repeated read and a fifth
different read fit the six-acquisition configuration. The final decision can
still request an authorized workspace write. The adapter uses its text-only
continuation after the effect. Unavailable tool requests and autonomous calls
keep their existing continuation behavior. A continuation sends the function
output with refreshed grounding and uses `previous_response_id` only within
that adapter call.

The attention log records `status=cache_hit` separately from fresh attempts.
`decisions_remaining` counts the maximum remaining runtime decisions after
that read, including the reserved final decision. It excludes a conditional draft correction and any provider
continuation. The prompt shows usable `acquisitions_remaining`, unspent
`unused_slots` and the separate `read_decisions_left` ceiling including
this decision. The latter excludes the reserved final answer. Either limit
can close reads. Earlier offers are historical and confer no authority.
The batch schema stays stable across changes to remaining slots while the
tool stays offered. Other menu changes can still affect prompt reuse.
Compare tool fingerprints with actual [cache diagnostics](cache-diagnostics.md).

Text cognition backends may perform backend-specific preparation before the
application announces readiness. The OpenAI adapter uses its single preparation
attempt to eagerly initialize and cache the client, then sends exactly one
minimal, tool-free Responses request with the fixed input `Reply ready.` using
the configured model. It supplies no instructions, runtime context, tools,
working memory, goal, prior response identifier, or operator data. The response
text and identifier are discarded, so preparation creates no attention episode,
conversation turn, memory, goal, persistence, or application effect.

`[APP] running` is logged only after preparation succeeds or reaches an
explicitly degraded result. A missing SDK, missing key, or provider failure is
an expected cognition-layer failure: it does not stop the rest of the runtime
and does not disable a later ordinary cognition attempt. Preparation has no
retry loop, periodic keepalive, special model, or prompt-cache optimization;
calling it again on the same OpenAI backend is a no-op, even if its one attempt
failed.

The adapter logs content-free `[COGNITION]` elapsed timings for that first local
client initialization and for each prewarm, initial, or tool-continuation
Responses API call. Provider-call ordinals are local to one backend instance,
and `cold=true` means only that the call is the instance's first outbound
provider request. A successful prewarm is therefore ordinal 1 and the first real
request is ordinal 2 with `cold=false`.
Request lines include character/tool counts and public numeric token usage when
the SDK supplies it; they never include prompt, result, identifier, or tool
content.
Independent requests gain continuity because the runtime explicitly selects
historical context. WorkingMemory, durable conversation history, semantic-memory
recall, and Job-specific context retain separate authority and selection rules.
Client prewarming does not create any of these stores or an execution session.
Image interpretation and bounded voice are separate implemented capabilities;
streaming and Realtime integration are not supplied by this text adapter.

For a physical cold-start check, restart the runtime and compare the startup
`component=client_init` and `provider_request=prewarm` lines before
`[APP] running` with the first `provider_request=initial` line after asking
`Say only: ready.`. This is a manual observation procedure, not a benchmark.

## Bounded continuation

Add `--initiative-continuation` only together with `--initiative`,
plus at least one of `--initiative-actions` or `--initiative-messages`; messages
require a configured console or enabled SMS route. Scheduling supplies the base
temporal effect. Initiative Request A remains a one-tool request. After an
applied effect, the runtime may make exactly one new independent continuation
request with fresh Runtime context, the same captured ActiveGoal identity, the
same episode-start WorkingMemory snapshot, the original attention stimulus, and
the first runtime-produced effect result. Its tool projection is fresh and
excludes the first tool; its first call consumes its budget even when rejected.
There is no continuation after a rejected or absent first effect.

The optional outcome request follows the continuation and describes one or two
effect results. `complete_goal` is available only when every requested effect
applied and the same goal remains active. Ongoing maintenance goals are not
automatically completed. The OpenAI adapter is unchanged: A, B, and outcome C
are separate `respond()` calls. Any `previous_response_id` is confined to the
adapter's internal tool-result continuation for one call and is never carried
from A to B or B to C. This adds no planning, retries, pursuit loop, or provider
conversation state.

## Semantic attention grounding

Autonomous requests render a generic `Attention stimulus` containing one
provider-neutral `Semantic observation` with its kind, source, and ordered
facts. It is runtime-generated rather than operator input. Current Runtime
context and Active goal remain authoritative; WorkingMemory may be stale.
`--initiative-platform-attention` opts thermal-warning and memory-pressure
raised/cleared transitions into the same goal-gated, single-flight general
initiative path. It adds no OpenAI tool, provider conversation, polling, or persistent
observation data.

## Self-inspection tool transport

The provider may receive the one exact `inspect_self(area)` tool. Tool-result
continuation remains scoped to that request; an autonomous post-inspection
decision is a fresh independent request without a previous response identifier.
See [Bounded semantic self-inspection](self-inspection.md).

## Temporal effect transport

The exact `schedule_followup(delay_seconds, purpose)` tool is a semantic effect
available to eligible autonomous and explicit operator episodes under the
existing goal and initiative gates. Provider tool-result finalization is confined to the scheduling
request. No `previous_response_id` or request survives the wait; due-time
attention is independent and uses fresh runtime/capability/memory projections.
See [Bounded temporal follow-up](temporal-followup.md).

## Current request boundaries

See the [current bounded episode grammar](architecture.md#current-bounded-autonomy-episode-grammar).
Provider state and response IDs never cross a temporal wait. An acquisition-informed
request and the optional distinct effect continuation are independent calls with
different policy gates.

## Job Workspace tools

See [finding and changing text](job-workspaces.md#finding-and-changing-text)
for scoped search, glob, ranges, preview and version-checked edits. These tools
share the existing acquisition and effect budgets.

Explicit operator dialogue receives `workspace_list` and `workspace_read` when
both the durable Job catalog and Workspace store are available. They use the
operator acquisition budget, duplicate reuse, and existing
post-acquisition choreography. They are intentionally omitted from general
autonomous initiative and non-Job continuation. The tools expose bounded
logical paths only, never physical filesystem paths or writes.

Workspace metadata is a current runtime storage observation. Artifact content
is authored non-authoritative working material, distinct from BRD state,
durable JobRun results, and persistent memory. A Job Workspace can exist without
any active or completed JobRun.

Explicit operator dialogue also receives `workspace_write(job, path, mode,
content)` when both stores are available. All four non-null arguments are
required; mode is exactly `create`, `replace`, `append`, or `upsert`, and
content has a 32,000-character cognition ceiling beneath the storage byte and
quota limits. `create` requires absence, `replace` requires presence, `append`
extends an existing artifact, and `upsert` writes a complete artifact whether
it is absent or present. `upsert` is appropriate for durable baselines and
current-state summaries rewritten across runs but potentially absent on their
first run. It avoids spending an acquisition merely to discover whether a
complete durable working artifact has already been initialized. It shares the
exact Job resolver used by reads.

This operator effect is absent from acquisitions, diagnostics, and general
autonomous initiative or continuation. It may be
used only when the current operator request explicitly requests or clearly
authorizes the durable write, never for proactive note-taking. One write ends
the finite operator episode, even when it follows multiple acquisitions.

Only `status=applied`, `published=true`, and `durability_confirmed=true` justify
an unqualified success acknowledgement. Rejection or unavailability does not.
An indeterminate published result means publication may have happened but
durability was not confirmed; cognition must claim neither durable success nor
definite failure. Workspace prose remains non-authoritative, and writing it is
not persistent-memory admission or a JobRun-result mutation.

Bounded Job work reuses the provider-facing semantic names with distinct strict
schemas: list takes only `directory` and `cursor`, read only `path` and
`offset_chars`, and write only `path`, `mode`, and `content`. No request exposes
`job`, `job_id`, name, run, or owner selection. The executable path revalidates
the captured exact current Job/JobRun/Task/ActiveGoal binding and derives the
owner from it before delegating to the same Workspace store.

List/read calls consume the ordinary two Job-work acquisition attempts. Outcome
grounding segregates their runtime-authoritative storage metadata and
non-authoritative prose from ordinary acquisition evidence, and excludes their
original acquisition ordinals from progress bases. An applied write consumes an
ordinary semantic effect and can evidence that mutation, but never the truth of
the authored claims. The same path serves manual, scheduled, and automatic
continuation episodes without preloading Workspace content.

Job-work action selection and outcome evaluation also receive only the current
exact-bound `JobProgress` snapshot, not earlier raw tool results or a transcript.
That runtime-owned snapshot may establish in a later episode that a named
bounded step was already earned, so cognition need not repeat a non-idempotent
effect solely to obtain fresh evidence. It remains distinct from model-authored
semantic continuity and from current-world evidence. Counter meaning must still
be evaluated against the Job and TaskGoal; arbitrary or unrelated progress is
not completion authority. New progress increments continue to require an
advertised, accepted current-episode wake, acquisition, or effect basis.

`JobProgress` does not reproduce the original evidence payload, make Workspace
prose authoritative, turn a rejected duplicate write into success, become
persistent memory, or survive restart. Its exact Job/JobRun/Task binding is
fail-closed and terminalization clears it.

Operator dialogue also offers [verified edits](job-workspaces.md#verified-edits-and-capacity).
One `workspace_edit_many` consumes the single effect. Each destination must
be authorized. Readback is local and requires no further model decision.
No extra delivery, actuation or scheduling permission is granted.
