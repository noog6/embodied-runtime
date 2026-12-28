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

## Proposed next step · a single repair mandate

A short-lived permission for an exact digest cannot cover bytes Cog has
yet to write. Keep this path available for supervised work. For unattended
repairs, review a distinct mandate before implementing it.

1. Nick specifies the product outcome and approves the immutable baseline,
   inventory.py only, a private draft workspace, fixed inventory-export-v2
   suite and image, wall-clock expiry, stop switch and aggregate budgets.
   Preserve RUN42 and the original failure. No shell, live inventory, test
   changes, release, new spending, repository or deployment authority.
2. Give Cog a bounded read-only view of the last exact source, owner
   priorities and verified failures. Let him stop, request a product
   decision or return a proposed replacement plus rationale and expected
   check changes. Capture all bytes and use a version-checked write.
   Reject stale parent hashes, a duplicate digest or a changed mandate.
3. The runtime creates a distinct real successor occurrence under the same
   mandate. Require exclusive predecessor reservation on both sides. Do
   not let the model mint IDs, delegate permissions or reset the allowance.
   Stop at three distinct test attempts or 90 reserved execution seconds,
   including the first corrected revision. Cleanup stays separately bounded.
4. There is no enforceable paid repair loop yet. Before enabling one, bind
   a priced backend, maximum input and output, and all retry charges to a
   pre-call reservation. The proposed 250,000 micro-USD cap applies across
   the whole assignment, including review and failed calls. Missing bounds
   or settlement block work. Existing post-call accounting alone cannot do it.
5. Stop on a pass, regression, repeated failure without material progress,
   uncertain evidence, expiry, cancellation or exhausted allowance. A first
   pilot could require the failing case set to strictly shrink with no new
   failures before another automatic attempt. Complete with a comparison
   of revisions, tests, unresolved issues and a recommendation for Nick.

First evaluate this policy offline with a shrinking failure set, repeated
failure, regression, revoked permission, duplicate successor and crash at
each reservation boundary. Measure routine operator interventions as well
as time and cost. No such mandate is issued by these changes.
