# JOB8 revision admission · MIRA-072 / COG-027 Stage 4C.2

The [internal adapter](../embodied_runtime/jobs/inventory_admission.py)
connects [snapshot capture](inventory-revision.md) to [review](inventory-feedback.md).
Stage 4C.3 routes specifically granted manual JOB8 occurrences through the
[delivery adapter](../embodied_runtime/jobs/inventory_delivery.py). It installs
no listener, authorizes no model calls and grants no repair. No changes to Mira, JOB22, the
original RUN42 path or inventory_replays are required.

## Preconditions for a future caller

Only a captured manual Cog JOB8 binding can use submit. The trusted caller
must always supply the same private, persistent, service-owned state directory
outside workspaces. Never accept a model-selected root. The assignment database
cog-002-job8-v1.sqlite stores full source snapshots. Protect it like the Job
workspace. Do not reset it between grants. The worker independently enforces
the same execution allowance in its private store.

Each root-owned, short-lived revision grant names a reviewed source digest,
run, task, sequential slot, commissioned bundle, suite, image and fixed
limits. A new task needs its own grant. Fully unattended successor authority
is outside this increment. The worker independently checks the deployed bundle.
The runtime authenticates the named worker UID before transmitting source.
There is no fallback to the original replay on error.

Reserve the exact frame in a FULL synchronous SQLite transaction before
sending it. Enforce distinct run, task and source, at most three slots and
90 seconds of execution reservations, separate from bounded cleanup. Require a
settled failure for every previous slot. Persist the worker's digest echo and
challenge, reread the source under live authority, and commit only on an exact
match. Only a complete verified packet may settle the attempt. Recheck the
binding after storing history before returning the view. Never use socket
loss, a stale view, an unverified result or a worker exit alone to authorize
another launch. There is no automatic retry or refund.

## Cognition boundary

The submission grant explicitly allows zero provider spend. Validation and
transport are deterministic. A separate accounting primitive supports a
future separately authorized assignment ceiling of 250,000 micro-USD.
reserve_call requires a unique request UUID and a trusted enforceable positive
maximum in integer micro-USD before a provider call. Round upward and cover all
billable components. Never use expected cost. record_call settles once from
trusted usage. Unknown or excessive usage keeps the reservation blocking
further calls and submissions. The accounting primitive does not control
ordinary Job calls, authorize a provider or derive a reliable provider bound.
Keep paid work disabled until a trusted caller covers every call and retry.

## Verification

Run from the runtime repo using a trusted paired ReFactory checkout.

```sh
python -B -m unittest tests.test_inventory_admission tests.test_inventory_feedback
RF_ADMISSION_PAIR=1 PYTHONPATH=/absolute/path/to/ReFactory python -B -m unittest tests.test_inventory_admission.Paired
```

The optional test uses three synthetic revisions, real Unix socket pairs,
temporary databases, a forked controller and a stub engine. Peer identities
and root ownership are simulated. No workspace program is run. Named socket
permissions, live interruption and recovery require separate commissioning.
A pass does not grant release.

## Stage 4C.3 · Job integration

Provision /srv/cog/data/inventory-admission as a persistent private directory
owned by Cog (0700) outside the workspaces. Never use a new directory to
retry. A trusted operator must separately approve each manual occurrence.
Use the existing job start JOB8 and job work RUNn flow. Install exactly one
matching root-owned grant **before** work. A revision-UUID.json grant
selects submission. A history-UUID.json grant selects evidence lookup only.
With no marker ordinary Job work can run, so verify the listener and marker
first. An invalid or conflicting revision/history marker fails the occurrence
without falling back to the model. Only Linux Cog, manual enabled JOB8
targeted at agent:cog and its current task and goal can enter. Simulation,
assignment and procedure experiment contexts cannot use this route.
The previous RUN42 replay remains separate.

The run report records the tested source and request, self-test, lifecycle,
independent export failures, owner priorities and next check. The summary
retains the highest-ranked issue and a short source identifier for the next
ordinary handoff. A completed evidence Job may contain a failed product
verdict. Unverified attempts fail the Job. This is deterministic delivery to
the Job record. It does not imply Cog read it, repaired anything or approved
release. No workspace writes, external messages or provider calls occur in
the adapter.

### Recovery

Use the companion ReFactory admission guide. Stop on a missing worker
claim or a local-only reservation. The operator must investigate. Never
recreate the original task or erase a reservation. A separate, newer
manual JOB8 occurrence can retrieve a worker-confirmed historical packet
with a fresh reader grant. The runtime checks the original ledger, frame,
acknowledgement where required, grant digest, evidence digest, reader and
live binding. Changed workspace bytes do not invalidate historical evidence.
No history packet certifies the current workspace.

A historical result can settle a lost reply once. Repeated matching reads
do not consume a new attempt or change the failed original JobRun. A
conflicting packet is rejected. An unresolved claim stays pending, and an
interrupted attempt stays charged and blocks the next slot. Preserve each
reader's permission, evidence and timestamp. A root-approved priority map
in that permission updates only failed cases on the same slot. Highest
reader run wins for each case. Submit the default priority explicitly to
restore it. The raw evidence and severity never change.

Run the paired drill with the same environment as above and module
tests.test_inventory_delivery. It uses temporary state, a virtual body,
a local socket pair, simulated accounts and a stub engine. A stopped and
reopened runtime reads the original receipt twice after a simulated loss.
No live service restart, model or Podman run is covered by this test.

## Stage 4C.4 · bounded autonomous repair

The [repair adapter](../embodied_runtime/jobs/inventory_repair.py) adds one
separate root-approved path for Cog's COG-002 inventory defect. Ordinary
manual revision grants still permit zero paid calls. There is no automatic
migration, schedule, configuration switch or preinstalled repair authority.

### Authorization and ownership

Review ReFactory's factories/software/repair.md alongside this change.
Require the original JOB8 inventory.py version from RUN42 and the retained
Stage 4B negative control. Require a fresh manual JOB8 occurrence, agent:cog
target, no procedure experiment, the private persistent state directory above
and unused assignment slots. The operator must approve the exact canonical
inventory-repair-v1 preview, including root run and task, fixed path, baseline,
negative request, bundle, image, model, tariff, attempts and deadline. The
root-owned marker is /run/refactory/repair-<root-task>.json. Its matching
worker endpoint is /run/refactory/worker/repair-<root-task>.sock.

Check the grant and listener first. With the marker installed, one manual
Job work command for that exact run can perform the whole chain. Without
a marker ordinary Job behavior applies. Never invoke an unarmed run as a
repair. The root has at most 900 seconds and three attempts including itself.
Remove the marker to revoke the remaining authority. Never reset the ledger.

Cog receives the source, failed checks and bounded evidence. One tool-free
decision may stop for a product question or propose a complete private
replacement and rationale. The runtime stores exact frames outside JOB8,
keeps RUN42 unchanged, and rechecks the original workspace version and
current binding before submission and commit. No shell, write to the
product workspace, deployment, new schedule or release permission follows.

Only an authenticated settled failure with a strictly smaller nonempty set
of failing cases qualifies. The runtime checks the completed predecessor,
receipt, remaining funds and unchanged Job. It burns the one successor edge
in SQLite before creating a fresh JOB8 run and task. ReFactory independently
checks the evidence chain and consumes one execution slot per accepted frame.
The model chooses no identifiers or budgets. Each run has its own report.
The initiating command returns the root outcome. Inspect later JOB8 results
for the final disposition. A completed run can report a failed product test.

### Cognition ceiling

[The priced call](../embodied_runtime/jobs/repair_call.py) requires the direct
OpenAI Responses backend, gpt-6-luna, default service tier, zero SDK retries
and no other model turns. Only authorize after verifying the deployed endpoint,
model, SDK, context ceiling, tokenizer and tariff against the approved bounds.
The local rate table alone cannot guarantee provider billing. No extra paid
components or proxy retries are allowed. If these bounds cannot be confirmed,
leave the mandate unissued.

Each task reserves 42,192 micro-USD before its single call, even when the
prompt is short. This covers 272,000 input tokens at 125 nano-USD each
(including cache writes) and 16,384 output tokens at 500 nano-USD. Input
text also has a 131,072 byte limit. The provider request sets the output
limit. Input is bounded locally and usage is checked again on return.
The durable assignment ceiling is at most 250,000 micro-USD. Settlement
charges every input token at the high rate, rounds up and requires consistent
usage, model and tier. Timeouts and missing or excessive usage keep a pending
reservation that blocks further spending. Malformed drafts with known usage
still cost money. Execution has a separate 30 s per slot, 90 s total allowance.

### Stop and inspect

Pass, model stop, no strict progress, exhaustion, expiry, cancellation,
unverified evidence and revocation end automatic work. Preserve all records.
Use the history path above for operator reconciliation of interrupted tests.
A recovered result never creates a new automatic edge. Inspect pending
charges separately before any future authorization. No restart or refund.
A pass permits review only. COG-002 stays on release hold.

Run the focused tests with ReFactory on PYTHONPATH and RF_ADMISSION_PAIR=1
using `python -B -m unittest tests.test_inventory_repair`. These use synthetic
inputs, simulated provider responses and isolated socket pairs with simulated
worker credentials and container results. Real commissioning remains separate.
