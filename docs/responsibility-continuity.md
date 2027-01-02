# Responsibility continuity

A Job is a standing responsibility. A JobRun records one occurrence. A
conversation can publish work in the same workspace after a run stops.
Check all relevant sources before reporting that nothing changed.

## Where to look before building another feature

| Need | Operator dialogue | Ordinary Job work | Contract |
| --- | --- | --- | --- |
| Identify responsibilities | Before future commitments compare activation, timing, conditions and delivery using the standing sample and inspect_job_catalog for plausible matches | Bound Job, shared discover_jobs or inspect_job_catalog when enabled | [Jobs](jobs.md) |
| Review an attempted standalone goal | Optional tool-free assessment against enabled summaries inside the operator episode | Job goals bypass review | [Goal review](jobs.md#optional-review-of-operator-goals) |
| Request a one-time report | Explicit console `job assign` permits an answer, existing Job reference, refusal or one new report | A single tool-free JobRun retains its result and source | [Assignments](jobs.md#one-time-report-assignments) |
| Attach a future SMS | Inspect the exact Job and have the operator authorize via the local console | Bound notice states and receipts inform the Job to avoid duplicates | [Job notices](jobs.md#finite-sms-notices) |
| Choose the next investigation | Read the relevant run report | Previous completed suggestion from the immediately preceding terminal run, where present | [Investigative continuity](#investigative-continuity) |
| Explain an exact run | job result RUN<n> or inspect_job_result | shared_inspect_job_run with exact_run when enabled | [Session evidence and durable outcomes](jobs.md) |
| Recover results | inspect_job_result or inspect_recent_job_results | Previous terminal summary on first work decision, shared inspect_recent_job_results or shared_inspect_job_run when enabled | [Shared reads](job-shared-reads.md) |
| Discover work between runs | Root file hints plus workspace_glob and workspace_search | Bound Job hints and shared catalog pages when enabled | [Workspace](job-workspaces.md) |
| Verify content | workspace_read or workspace_read_many with explicit Job/path pairs across Jobs | Own workspace_read, workspace_range and workspace_search, optional shared reads for another Job | [Workspace](job-workspaces.md) |
| Continue a truncated document | Use workspace_read at next_offset_chars, or workspace_range for a shorter slice | Same Job and version only. Report missing coverage when blocked | [Paging](job-workspaces.md#reading-a-long-document) |
| Diagnose a failed read | Tool outcome, then bounded run history when available | Bound read result and existing permitted diagnostics | [Workspace](job-workspaces.md) |
| Reuse a claim | Explicit search_findings and optional cue-based selection | Latest eligible same-Job claim and deliberate search_findings | [Findings](findings.md) |
| Shorten a reply | Prefer the latest same-channel working-memory answer unless another target is specified. Use its CONV for clipped text | No new dialogue access | [History](conversation-history.md) |
| Recover a decision | Check authorized request and history evidence early | A relevant artifact or prior result may record it. No new access to operator conversations | [History](conversation-history.md) |
| Preserve an open question | Inspect or administer through the console | Opt-in Focus carries one question. A blocked question schedules nothing | [Focus](job-focus.md) |
| Review a document | Current episode read receipts with version and character range | Attribute claims to sources and check the persisted JobRun report separately | [Jobs](jobs.md) |
| Resume one occurrence | Exact Run result with session continuation evidence | Latest summary, references and historical Job snapshots for work. [Bounded shared document excerpts](jobs.md#shared-document-history) also reach outcome decisions within that live occurrence | [Jobs](jobs.md#semantic-continuity) |
| Improve a method | Review versions and inspect supply through the console | Approved per-Job procedures with matching previous feedback where enabled | [Procedures](job-procedures.md) |
| Retain a personal fact | Deliberate recall subject to tool stage and admission policy | Check the actual offered tools | [Memory](persistent-memory.md) |
| Revisit multiple Jobs | Check the active profile and allowed evidence | Existing scoped rotation requires shared access and a source plan | [Reflection](reflective-continuity.md) |

[Offline revision submission](inventory-revision.md) captures a bounded JOB8 snapshot for independent acceptance. It grants no execution authority.
[Revision admission](inventory-admission.md) routes a separately granted manual Cog JOB8 revision or history read through independent worker and runtime reservations. A completed JobRun may report a failed product test. No general execution tool is offered.
[Bounded repair](inventory-admission.md#stage-4c4--bounded-autonomous-repair) additionally permits a separately authorized chain of up to three private JOB8 drafts. Each successor needs verified progress and prepaid capacity.

[Availability repair](maintenance-preview.md#availability-module-repair) applies the same accounting and successor checks to a separately authorized module. Independent observations can guide a private revision. They confer no application access or release authority.

[Offline software handoff](software-handoff.md) exercises a recorded inventory failure
in private test stores. It offers no live execution or dispatch.
The separate [controlled replay](software-handoff.md#controlled-live-replay-stage-3b)
uses one manual Cog JOB8 grant. Historical lookup cannot resubmit or
complete an interrupted owner.

[Offline successor reviews](simulation.md#offline-successor-review-mira-056)
use retained exports and a separate operator directory. They confer no
runtime capability and do not enter the Job handoff.
The [inventory lab](inventory-investigation.md) uses a private Job catalog for one approved comparison and has no live Job authority.
[One-use motor delegation](simulation.md#one-delegated-successor-mira-057)
requires local operator authorization against the current Job ledger.
The Job may initiate a scoped simulation or decline. The campaign owns the
second opportunity and exposes its state in simulation inspection.

Check the live capability catalog and tools offered for this decision.
Implementation, configuration, availability, authority and observed
success are separate facts. A repository example cannot establish the
active installation. Keep this table aligned with changes to those paths.
See [deployment](agent-deployment.md) before updating an installed definition.

## One source, two views

An explicit operator catalog request adds root metadata to each returned
Job, including disabled entries. The initial standing sample stays small.
For ordinary Job work the runtime builds a same-Job handoff at first use,
then reuses that snapshot for the occurrence, including subsequent work
and outcome evaluation. It excludes dedicated procedure experiments and
authorized simulation work. It adds no acquisition, provider call,
configuration key, worker, migration or separate record. The extra context
can increase input tokens. No new rights to read other Jobs, send a message
or control hardware follow from this context.

- The previous terminal run is selected by lower run ID, including stopped
  and interrupted outcomes. Its summary is capped at 320 characters.
- The latest Finding by publication time and ID must come from a completed
  run of the same Job. Its source can differ from the previous run.
  Its claim is capped at 400 characters. Treat clipped claims as incomplete.
- The workspace hint lists up to three root files by descending modification
  time, then descending name, with omissions and nested-directory presence.
  It reads metadata only. Paths are historical data. Use an explicit read
  for contents and version. No recursion, file hashing or image decoding
  occurs during discovery. More than 100 root entries yields scan_limit.
  Unsafe or unreadable sources yield unavailable. Other evidence remains usable.
- Sources are sampled separately. A path can disappear or be replaced.
  Modification time alone cannot establish authorship, approval or what
  changed. A missing source cannot establish inactivity. An important file
  may fall outside the newest three. Use listing and paging as needed.

## Investigative continuity

Every ordinary Job gets the same opportunity to use earlier work, even
when Focus and Procedures are off. Before spending its reads, the agent
considers what must be checked now, which uncertainty a permitted read
could reduce and when a repeat would be useful. Urgent duties, the current
assignment and fresh evidence take priority. A changed assignment can make
a same-Job suggestion obsolete. The runtime never dispatches it as a tool call.

Use the existing result summary for the decision and remaining uncertainty.
When one read could materially improve a later decision, a completed report
can end with a separate paragraph like this one.

```text
Next check: If voice is still unavailable, compare effective voice settings with the declaration. Configuration alone cannot verify audio.
```

The handoff projects only this suggestion under `previous_run.report_suggestion`
alongside the source Run ID, status and time. The exact marker is `Next check: `
followed by one printable line. Existing reports ending in the standalone
heading `Recommended next verification` and one following line also qualify.
The paragraph must start the report or follow a blank line. An oversized
suggestion is marked omitted above 400 characters so a condition or warning
cannot be clipped off. Other layouts stay in the report. Respect strict output
formats and omit the suggestion when no useful check remains.

Only the immediately preceding terminal Run qualifies, and only if completed.
A later occurrence supersedes the suggestion, including when it supplies none.
No older search, new record, automatic retry or precheck change occurs.
The excerpt is historical authored data, never fresh evidence or permission.
Read the original if consequential details or qualifications are missing.

Focus remains the opt-in question that can persist across many occurrences.
Keep a valid blocker until evidence changes. Reassess it when completing work
and retire resolved questions with a reason. Procedures remain reviewed
methods. Neither mechanism needs to hold every possible next read.

### Communications example

A communications review spent both reads on health and a baseline, then
recommended a configuration check in the report. Its short summary omitted
that recommendation. The next review can consider configuration before
using its first read and still compare the baseline. A separate blocked
handset-receipt Focus can stay intact. The configuration cannot establish
delivery and the question supplies no authority to send a test message.

`tests.test_responsibility_continuity` exercises both report formats,
restart, a blocked Focus, isolation, omission and supersession with scripted
cognition. In live reviews check whether evidence selection changed, whether
the uncertainty narrowed and whether the following review retired the check
or explained a continuing blocker. A new report alone cannot establish learning.

## One optional verification read

Ordinary Jobs start with two attempts. After two successful acquisitions
using different tools, a live Job may verify a supplied report suggestion
or reconcile inspected history, a catalog or a result with another source.
For example, after health and retained run history, a nightly review can
check live storage even without a prior suggestion. Follow-up context
identifies earlier reads excluded at verification or when reads close.
The history or record route requires `inspect_run_history`,
`inspect_job_catalog`, `inspect_recent_job_results` or
`shared_inspect_job_run`. Discovery alone does not qualify. Initiative,
the current binding, routine budget and tool permissions still apply.
A rejected attempt spends a slot. A blocked Focus alone grants nothing.

Only an unused tool from the current menu can provide the third read.
For the history and suggestion routes, eligible names are `inspect_self`, `inspect_runtime_health`,
`inspect_effective_config`, `inspect_job_catalog`, `shared_inspect_job_run`,
`shared_workspace_read` and `workspace_read`. There is no extra scene
capture, effect, retry loop or scheduled follow-up. Choosing a third read
can add a provider decision before completion. See also [workspace maintenance](#workspace-maintenance). Stop early if the evidence
already suffices.

For Mira, test whether an offered configuration check clarifies voice
availability while leaving handset receipt open. For Cog, check whether the
morning briefing compares the nightly report with later workspace material.
A stopped run can precede substantial review work. An unread file or a
timestamp cannot establish the contents or lift a hold.

Use [run history](run-history.md#investigation-evidence) to count eligible
decisions, verification attempts, successes and opportunities declined.
Compare consecutive reports for resolved questions, useful deferrals and
unsupported repetition. Review cost per occurrence alongside these counts.
Scripted tests establish that the routes work. Only subsequent live runs
can show how often the model chooses them or improves its advice.

## Closing the loop

For a briefing, check relevant decisions early and compare terminal state
with later work. Cite exact versions for consequential claims. Use a
prior Finding to choose a relevant verification. In the next result
identify what changed and why. When authorized, preserve a genuinely new
claim with its evidence. Repetition adds no independent support. No
automatic promotion to policy, persistent memory or approval occurs.

A capability review can carry a prior camera failure into the next check.
A later zero counter with an unknown reset window leaves recovery uncertain.
A communications review can keep a receipt question open without resending.
Agent mandates decide which differences warrant interruption.

## Regression case

JOB3 stopped before its review was completed through operator dialogue.
The audit found that the catalog alone missed those later documents and a
dialogue-only hold could leave recent context. Listing two workspaces,
reading three files, searching history and reading the catalog cost seven
acquisitions against a six-read ceiling.

Run `python -m unittest tests.test_responsibility_continuity`. The synthetic
replay stops JOB3/RUN2, writes through operator cognition, preserves a
decision only in dialogue, evicts recent turns and reopens the stores. A
remote-text briefing discovers a renamed roadmap and both review products
in five acquisitions including history. A scripted reader verifies evidence
availability. It cannot establish that a live model will select it, cite it
or judge it correctly. The tests also cover scope, completion gates,
partial listings and failed reads.

A later live briefing found both Jobs but spent its last four acquisitions
against JOB2. Three paths were rejected. The original arguments were unavailable.
The regression in `tests.test_workspace_cognition` models one plausible cause
using parent paths. After catalog and runtime checks, the scripted operator
receives the rejection, retries all four files across JOB2 and JOB3 within
six acquisitions, then sees the failure category on a subsequent turn.
This tests recovery mechanics independently of live model choices.

When adding a capability, document the existing source, reader, permission
boundary and test here. Prefer a regression fixture over a new deployment
mode. Revisit temporary mechanisms when their owner can demonstrate stable
benefit or retire them.

## Availability and use

Three root paths and one Finding are starting points. A recent storage
claim can displace an older, relevant voice observation. The regression
retrieves the latter with search_findings and places it alongside fresh
health reporting voice unavailable. A fourth file containing a decision
is omitted from the hint and recovered by listing and reading. Older
approval and newer hold are both recoverable in order after restart.
These checks measure evidence supplied. The script chooses the requests.
Only an independent response can show whether an agent notices an omission,
rejects a stale conclusion or correctly identifies the controlling decision.

Before adding report suggestions, a local Python 3.13 measurement counted characters in job_handoff and the
increase in json.dumps of a one-Job catalog after enrich_catalog. Fixtures
used short ASCII strings, no prior work initially, then the two completed
Findings in the voice test, then summary.md, decision.md and synthesis.md.

| Fixture | Handoff characters | Added catalog characters |
| --- | ---: | ---: |
| Empty | 434 | 99 |
| Prior outcome and Finding | 742 | 157 |
| Plus three root paths | 957 | 383 |

These are examples per inclusion, excluding wrappers, tool schemas and
static guidance. Timestamp precision, escaping, number of Jobs and repeated
decisions affect totals. Measure cached and uncached provider tokens and
cost per successful responsibility separately.

With investigative continuity, the work guidance adds 366 characters per
inclusion and the outcome guidance adds 626 instead. A 371-character ASCII
communications suggestion added 403 characters to the serialized handoff.
These figures exclude section boundaries. The mechanism uses existing calls
and acquisition limits. Longer inputs can still increase cost.

## Engineering priorities

1. Evaluate actual behaviour on isolated, authorized state with the deployed
   provider. Include unfamiliar requests, superseded approvals, unavailable
   evidence and quiet cases. Keep observations separate from capability claims.
2. Audit decision and acquisition limits, stage changes, duplicate reads,
   reserved actions and automatic context. Compare current limits, higher
   isolated limits and visible time, cost and context allowances under a hard
   ceiling. Keep production defaults fixed during comparison.
3. Treat immediate context, discovery aids and original evidence as three
   views of existing records. Verify source references, missing coverage and
   corrections. Judge reuse by decisions improved or repeated work avoided.
4. Use existing Findings where appropriate to record recurring impediments.
   Capture the attempted outcome, evidence, impact, recurrence and remedy.
   Distinguish knowledge, capability, discovery, resource, authority, environment
   and interface limits. A reported limit grants no right to remove it.
5. Keep factory coordination with the owning application. Require enforced
   permissions, combined budgets and duplicate protection before dispatch.
6. On model changes compare current guidance with reduced, removed and
   alternative guidance on representative workloads. Retire compensating
   instructions when simpler approaches preserve outcomes and boundaries.
7. Profile static and dynamic context, schemas, caching and wasted reads.
   Consider consolidation only after measuring a gap. Preserve source
   permissions, retention and provenance in any derived account.

### Workspace maintenance

Two successful, distinct local text workspace acquisitions that include
a search, read or ranged read can also unlock the optional third read.
This route alone offers only an unused local read, range or diff. The
ordinary history route retains its existing choices. Both routes share
one verification slot and existing routine budget checks. Listing and
globbing alone remain insufficient. Workspace listings include quota
evidence. Operator dialogue supports [verified multi-file edits](job-workspaces.md#verified-edits-and-capacity).
For cadence assessment, inspect the Job catalog markers alongside actual outcomes.

### Synthetic inventory observations (MIRA-074)

A local Cog console dialogue can acquire one all-stock observation using
`inventory_available` with an empty argument object. The separate inventory
feature in the capability catalog continues to describe runtime features.
No grant is shipped. The query is absent from Jobs, initiative, voice, remote
text, unspecified interaction contexts and other profiles. There is no shell,
SQL, version selection, path argument, service control or release operation.

The [client](../embodied_runtime/inventory_query.py) expects a root-owned
/run/refactory-availability directory and permit.json with exactly request_id
(canonical UUIDv4), snapshot_sha256 (lowercase hex), snapshot_at and expires
(positive Unix seconds at most 300 seconds apart). The peer/query.sock listener
and its directory must belong to refactory-ops. Both processes authenticate
their peer using Linux credentials. This assumes exclusive trusted local UIDs.
A permit is single-use. Keep it unchanged until the answer is returned.

One valid peer supplies a bounded inventory.available.v1 response for
lab-synthetic. The client checks the request, approved source and adapter,
snapshot identity, clock, scope, physical verification and complete coverage.
It sends no operator prose. A single aggregate acquisition consumes a read
slot and leads to text-only follow-up. It bypasses the duplicate-read cache.
The permit is checked again before follow-up and at completion. Revocation
or expiry suppresses the answer. History may contain prior conversation
text and never establishes current stock. Check the actual observation and
the operator answer separately. See the [freshness policy](#evidence-freshness).

For single-use commissioning use an isolated, operator-approved snapshot and a new
window for each question. Compare a second changed snapshot and complete zero
against missing or unavailable data. Report units separately from distinct IDs.
Physical availability remains unknown. Disable by revoking the permit and
stopping the broker. No robot deployment or persistent grant is required.

#### Standing synthetic reads

A separate, optional inventory.window.v1 mode uses root-owned standing.json
and snapshot.json in the same volatile directory and a distinct peer/window.sock.
Presence of both authorization modes disables the query. The operator controls
the one-hour, ten-attempt window and publishes synthetic generations separately.
The broker serializes reads, charges reservations before isolation and refuses
restarts. A new publication cannot replenish the budget. The runtime checks
host, boot, fixed caller and dataset, product pins and a snapshot age under
300 seconds. A missing or stale generation offers no tool.

Each operator turn binds one grant and generation. Only a selected tool gets
a fresh request UUID. The window request and reply carry version, grant and
generation in addition to the original aggregate contract. Reject mismatches
and strip those identifiers before model composition. Recheck eligibility
before dispatch, after receipt, before composition and on return. Expiration,
revocation or replacement invalidates a pending answer. A consumed last slot
can finish under the same valid grant after the listener closes. Removing the
grant and stopping the broker disables future reads. Prior conversation text
may remain historical evidence and cannot establish a fresh count.

No configuration, grant, product files or operational dataset ship with this
client. Scope remains local Cog console dialogue only. No writes, SMS or Jobs.

### Inventory receiving (MIRA-077)

The attached [console server](../embodied_runtime/console_server.py) passes
the original command ID to the [intake client](../embodied_runtime/inventory_intake.py).
This explicit operator effect runs outside dialogue and Job continuation.
The Linux trust boundary is the local Cog account. There is no per-person
identity claim. Keep the feature disabled when that account is shared.

The client checks a separate root-owned grant, the writer peer, and the
request, dataset, store, grant, release and payload binding on success.
The external broker owns durable receipts. Runtime command history has
limited retention and is never used to establish a commit. On cancellation,
lost reply, invalid evidence or grant loss, use the original ID for an
authorized status lookup. No automatic resend. The client has no durable
pre-dispatch queue. A missing receipt alone cannot prove a request will
never commit. See [console](console.md) for syntax. Existing single-use
and standing observation grants remain scoped to their original datasets.

#### Persistent synthetic observations

An optional inventory.projection.v1 standing window uses the existing
console tool and peer. A separate root-owned grant binds one synthetic
store UUID. The descriptor and both wire directions bind its generation
and integer revision. The intake account invalidates the volatile generation
marker before a new receipt commits. The client compares its link text
without following it at offer, query and final answer checks. The store
identity, revision and grant stay outside the model observation. No path
to the private database or receipt history is needed.

Missing or mismatched evidence invalidates the observation. Never infer
zero from an unavailable read. Existing fixture and single-use semantics
remain separate. A refresh cannot extend authority. Replacing the reader
requires a new grant. See [console usage](console.md#persistent-synthetic-availability).

### Evidence freshness

Shared runtime grounding applies to operator dialogue, attention, goal
continuation and Job decisions. For a changing fact, check the subject,
scope, observation time, coverage and authority. An old health check,
battery reading, backup result or inventory response remains historical
when read again. Prior working-memory turns carry an explicit historical
scope. Use history for recall and comparison. Keep a present unknown
separate from an observed zero. Each capability owns its validity rules.
This common instruction does not mechanically verify arbitrary prose.

The first enforced case is the local Cog console aggregate spare count.
The model still chooses whether to request the existing capability.
The [client](../embodied_runtime/inventory_query.py) grounds supported
English aggregate questions in a complete result from that turn, before
memory and conversation persistence. No offer, an unused offer or an
unsuccessful read yields uncertainty without quantities. Existing checks
suppress observations that lose authorization during follow-up or delivery.
The narrow wording checks cover the commissioning question and common
variants. They do not classify every language, topic or compound request.
They cannot authorize reads, turn aggregate results into filtered totals
or confer permission for historical disclosure.

### Local inventory v1

For opted-in [attached production inventory](console.md#local-production-inventory),
the broker owns durable write receipts keyed by console ID. Supported aggregate
questions bypass dialogue and read the broker on every request. Never infer
a commit from conversation memory or replay an uncertain console write.

### Inventory v0.2 operator requests

The optional [operator inventory route](sms.md#operator-inventory) binds
text to the accepted provider envelope or console request before dialogue.
The broker resolves selectors and records mutations and ambiguity decisions.
Repeated provider delivery retains the same write identity across restarts.
Chat memory, Job activity and previous replies grant no inventory authority.

### Inventory tools v0.3

Production tools are scoped to one authenticated operator dialogue turn.
The transport supplies identity and the broker owns write receipts.
No Job, voice request, historical tool result or image grants write authority.
Store only a short-lived reference to the pending request in the channel.
v0.3.1 retains this reference across local clarification without renewing
its deadline. A dispatch, even one with an unknown outcome, clears it.
A location reply has its own identity and cannot change the quantity
or item. The broker expires the draft independently and consumes it once.
A restart drops the conversational reference. Check the receipt or search
before repeating any uncertain write. Local results are omitted from model
history and replace any generated claims on handled requests.

v0.3.2 offers inventory tools throughout authorized operator dialogue
including MMS. The runtime validates proposals after selection. A request
for the next photo carries explicit intake fields for one message in that
SMS session. A separate channel-local reference identifies a verified
intake for ten minutes. The broker matches its origin, description, age
and revision under the writer lock. Stale references require a fresh
exact selector. Neither reference comes from chat memory or travels to Jobs.

In v0.3.3 v3 dialogue uses no English intent parser. Cog can request the
latest single MMS for this channel within ten minutes. That decision
offers only intake next. For a text write, the runtime holds a single
fixed proposal for one review decision with no other
tools offered. A confirmation revalidates the original arguments and
expiry before dispatch. This is model self-review, not independent proof
of operator intent. Only a previously reviewed next-photo request can
supply missing text authority for a single uncaptioned image. The broker
remains authoritative for deduplication and stock. Ordinary free text
without a tool result is never a receipt.

### Inventory dialogue audit v0.4.0

The previous operator path had two exits. The SMS handler called the
local client before cognition, and a selected tool replaced the model's
answer with broker text. This stranded the continuation offset outside
the reasoning loop. Workspace reads already acquire evidence before a
later decision. The memory tool has its own admission result and final
response. Synthetic pilots intentionally constrain replies. Those paths
serve different purposes and need no global routing change.

Operator dialogue now follows these rules.

- The SMS handler can decline a console command. Only the authorized
  operator turn offers production tools. Local administration stays separate.
- Summary and detail fetches consume at most four pages of eight rows
  each per call with one seven-second deadline. A channel cursor lasts
  ten minutes. Changed revision discards incomplete evidence. Up to three
  observations can feed the existing bounded decision loop. Never describe
  partial coverage as complete.
- After reading stock, v0.4.0 offered further inventory reads and the existing
  remember capability when configured and within budget. Admission still
  needs an existing subject and verbatim operator evidence. A communication
  preference alone needs no inventory read. A stock result cannot establish
  the preference. After a write the response stage has no tools.
- Acknowledgements and verified outcomes feed Cog's final answer. The
  runtime withholds broker IDs and raw replies. An unknown commit returns
  a local warning. Reconcile before retrying. Model prose is fallible.
- Keep evidence within this turn. The next turn can resume a partial read,
  learn that the last list ended or refer to a recent intake. Reacquire
  current stock. Do not treat prior conversation as a fresh observation.

### Inventory condition coverage in v0.4.1

The runtime used to reject empty detail queries even though the broker
supported them. Now an empty detail query covers the whole store using
the same revision and continuation checks. The separate inventory_conditions
read scans every lot at one revision and returns bounded evidence, including
zero-quantity lot count and omitted example count. Summaries remain minimal.
The guide at tool selection and after a read explains how to obtain missing
condition evidence. No keyword router, new grant or write path is involved.
Historical statements, current recorded condition and physical testing are
different evidence sources. A missing or invalid report cannot prove zero.

### Investigate and act in v0.4.2

An authorized operator can ask for one whole-lot condition change. A read
can lead to a condition proposal at its observed revision. The selector
must come verbatim from the current message. Review receives only the
fixed proposal and the operator context, with the inventory observations
removed. Intent and completeness of the description depend on model
judgment. Review cannot change fields. No intake, quantity, assignment
or location write becomes available from a read.

The broker resolves against all names under the writer lock. A direct
condition proposal uses the current transaction. A proposal following a
read additionally requires the same revision. Declines are terminal.
Confirm the request receipt, reported condition and any expected next
revision before reporting success. Reconcile unknown outcomes locally.

## Motor Skill Factory evidence

The [PO-0002 manual Job](motor-order.md) binds a single worker claim to
the original Cog occurrence. A later inspection retains that identity and
labels the evidence historical. The Job result separates verified facts
from model commentary. Dialogue has no direct launch or filesystem tool.

The [PO-0003 operator commands](motor-order.md#po-0003-on-cog-serve)
create or reuse a separate manual Cog Job for grid sweeps. The worker owns
one exclusive directory per source Run. The runtime validates row coverage
and recomputes the summary from the retained table before asking Cog to
interpret it. An inspection preserves source ownership. Neither an
assessment correction nor an inspection initiates a new sweep.

[PO-0004 balance](motor-order.md#po-0004) reserves a distinct manual
Cog Job and worker namespace. The same grant and evidence checks feed a
free-body contact summary. Normal and forced-cutoff cases, hold, transfer,
recovery and strikes have separate counts. A completed assessment can
report zero transfers. The private CSV stays with the source Run.

[PO-0005 dynamics](motor-order.md#po-0005) adds a separate manual Cog Job.
The worker checks each trajectory digest against the CSV. Cog checks
the table and compares paired resolutions. Only aggregate metrics and
identifiers reach the assessment. A completed report can have zero
qualifying motions. Historical inspection uses the source claim and
does not launch a second simulation.

[PO-0006 gait training](motor-order.md#po-0006) is a manual Cog Job.
A one-use grant binds one plan to its task, source, revision and worker.
The transient supervisor continues after SSH disconnect. The worker retains
the optimizer ledger. Cog compares held-out checkpoint pairs and the operator
receives a report and pose replays. Inspect a complete source separately.
No automatic resume, controller promotion or change to JOB6.

### Mira active slide training

[PO-0007](motor-order.md#po-0007) binds a manual Cog JobRun to one
simulation grant. motor_order routes to motor_stroke for paired gait
and slide evidence. scripts/po0003.py commissions the isolated worker,
finish_stroke.py collects the result and training_reel.py renders as the
operator. Inspect a completed source by its run number. Keep RUN69 as
historical control provenance. No scheduled work, physical motion or
automatic controller promotion follows. See test_motor_stroke and test_po0003.

### Rocker simulation

[PO-0008](motor-order.md#po-0008) uses a manual Cog JobRun, motor_order
routing and motor_rocker validation of paired speed results. The operator
helper scripts/po0003.py binds a single grant for motor-rocker.service.
finish_rocker.py collects the result and delegates replay rendering to the
operator. Recover a completed source through inspect with its run number.
See test_motor_rocker and test_po0003 for evidence and handoff checks.
No scheduled work, controller promotion or hardware access is added.

For an active Cog Rocker submission, inspect_job_runtime also projects
the worker's provisional, run-bound observation into the matching live
context. This cannot mint JobProgress, complete an order, authorize
continuation or establish a winning gait. See test_rocker_status.

### Cog workload supervision

The [automatic admission policy](jobs.md#cog-supervision) acts before a
claim or automatic episode. Scheduler polls use grant-bound observations
for advisory checks. Exact-context state ends with the Run. Operator SMS
subscriptions and receipts stay in the existing notice book. No reading
advances a Job, replaces accepted evidence or permits worker control.
