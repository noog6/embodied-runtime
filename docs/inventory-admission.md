# JOB8 revision admission · MIRA-072 / COG-027 Stage 4C.2

The [internal adapter](../embodied_runtime/jobs/inventory_admission.py)
connects [snapshot capture](inventory-revision.md) to [review](inventory-feedback.md).
It does not register an action, change the app dispatcher, install a listener,
authorize model calls or grant a repair. No changes to Mira, JOB22, the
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
Stage 4C.3 must reconcile unfinished slots without relaunch, preserve late
results as history, provide operator priority persistence and connect the
authorized action to Cog. A pass does not grant release.
