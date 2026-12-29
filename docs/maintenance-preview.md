# MIRA-073 • Offline maintenance input

The shared runtime can inspect a proposed inventory maintenance order in tests.
No Job dispatch, transport, grant, background task, spending or workspace edit is
connected. The old JOB8 flow remains separate. The companion ReFactory snapshot
reader owns Git access. Keep operator identity in private deployment settings.

Pass trusted Order, Pins and integer Unix time separately to
jobs.maintenance_preview.consume. Never trust these fields just because the
packet contains them. The expected manifest is reconstructed from exact bytes.
Each file has its own stream of Page records with fixed path, contiguous zero-based
byte offset, whole-file SHA-256, raw bytes and boolean final marker. Maximum 64
pages of up to 16384 bytes each, 65536 bytes total per file. Assemble before UTF-8
validation. Workspace character offsets cannot be reused as byte offsets.
Source, documentation and prior decisions are data only.

The producer and consumer share a canonical ASCII JSON test vector. The immutable
Budget model simulates one outstanding reservation per assignment. Retain the
latest returned value. Unknown usage keeps the reservation. The successor check
requires settled, clean evidence, the exact latest draft and a strictly smaller
nonempty failure set. It assumes an independently checked receipt and must be
followed by a full reservation before another call. The model cannot prevent
process restarts or concurrent replay. A live implementation needs durable
one-use claims, verified peer and owner bindings, budgeted documentation, a
separate baseline receipt and crash reconciliation before any spending.

From this checkout with the paired ReFactory source adjacent:

    PYTHONPATH=../ReFactory RF_ADMISSION_PAIR=1 python3 -B -m unittest discover -s tests -p test_maintenance_preview.py

The two copies of jobs/maintenance.py and factories/software/maintenance.py
must agree byte for byte on the manifest. Update both fixtures together.

## Baseline evidence before commissioning

jobs.maintenance_evidence.review validates a canonical inventory-baseline-preview-v1
against independently expected order, source, guide, pins and time. It reconstructs
the summary from all 15 fixed observations. Six cases use an open SQLite session
(existing directories and directory aliases). Nine use a fresh CLI. The two
routes are distinct and cannot be substituted. Any gap blocks a clean reproduction
even when another case failed. A v2 regression also requires review.

The reproduced flag describes the offline observations only. Authentication,
fixture identity, live accounting, containment and cleanup remain separate
requirements. Never route a preview into live repair or treat it as a receipt.
The producer must supply the same independently reviewed offline suite digest.

## Commissioning evidence

Use `jobs.commission_evidence.review_pair(raw, expected_digest=..., batch=...,
bundle=..., control_source=..., candidate_source=...)` offline on the exact
inventory-commission-v1 bytes (up to 8192 bytes, no trailing newline). Supply
the batch and approved worker and source hashes from independently reviewed
inputs. Obtain the record digest separately from the trusted worker operator.
A digest copied from the same untrusted handoff cannot authenticate it.

Both roles must have separate request and container identities, positive
elapsed time within 30 seconds, confirmed cleanup and a passing original
suite including every export case. The fixed case order determines the route
for each extension observation. Review recomputes both summaries and requires
a clean synthetic control and a reproduced candidate failure without gaps.
An unexpected clean candidate also stops this particular commissioning check.
Inspect worker evidence for the reason. This review cannot independently
observe isolation, prove causality or authorize repair, release or spending.
There is no listener or Job integration.

## Manual inventory maintenance

A separate inventory-maintenance-repair-v1 marker selects one manual Cog
occurrence on a fresh Job above 9 named exactly
`Lab inventory maintenance (restricted)` targeting agent:cog, with no procedure
experiment. Use a dedicated unscheduled Job with no triggers. Keep the Job
description limited to authorized maintenance and direct it to stop if the
restricted route is unavailable. Never start generic work as a substitute.
The earlier JOB8 contract and its ledger remain separate.

Before work, verify the operator-approved root marker at
/run/refactory/repair-TASK.json, private peer listener and four root-owned files
in /run/refactory/maintenance-TASK (manifest.json, inventory.py, PRODUCT.md,
pair.json). The runtime checks the exact canonical manifest, frozen source and
guide and a complete 15-failure baseline against approved pins. Only the
authenticated worker can admit a submission. The model gets no tools, live
data, repository access or publication rights.

Precreate /srv/cog/data/inventory-maintenance/ASSIGNMENT as a fresh private
0700 runtime directory. The reused SQLite ledger retains its legacy filename
inside this separate directory. Preserve it across interruption. A maximum
of three private drafts can be tested within 900 seconds, each with a 30 s
test allocation. Before each tool-free draft the existing pricing gate reserves
the worst case (42192 micro-USD at the pinned rates) against one aggregate
cognition ceiling of at most 250000 micro-USD. Unknown usage blocks continuation.
The ceiling covers model cognition only.

The worker rechecks the earlier suite and all 15 extension cases on each
revision. The runtime independently validates the packet and reports the
remaining S2/P1 scenarios. A verified partial improvement can reserve one
successor after terminal Job completion. Passing, regression, no progress,
revocation, evidence gaps or insufficient budget stop the chain. A lost
delivery must be reconciled against retained worker evidence before any
new authorization. No automatic restart, product mutation or release.

For the paired synthetic drill, make both checkouts importable and run
RF_ADMISSION_PAIR=1 python3 -B -m unittest tests.test_maintenance_repair.

## Reporting a negative result

A completed Job can report a failed product test. Validate the original
case tuples, lifecycle and developer exit alongside the extension matrix.
A prior failure prevents automatic succession even if all extension cases
pass. A receipt with gaps, contradictory results or unverifiable cleanup
cannot settle the submission. Commissioning still requires a passing
original suite. Do not interpret a missing receipt as a product verdict.

For a reviewed historical draft whose only failure was self-test exit 1,
the operator can use inventory-maintenance-retest-v1 on a new manual
occurrence of the same restricted Job. A separate assignment and state
directory allow one reservation of 42192 micro-USD. No previous grant is
reused. Keep the original product snapshot and commissioning pair and add
root-controlled draft.py and observation.json. The retry object binds the
old assignment, controller, request, source and canonical observation digest.
The worker separately verifies the retained files. The model receives the
draft and bounded test facts without raw process streams or a proposed fix.
The operator reviews any new draft separately. No release authority follows.

## Availability module repair

The optional Cog-only availability-repair-v1 contract uses the existing
restricted manual maintenance Job, one foreground peer, the prepaid cognition
ledger and checked successor mechanism. Installation starts no Job and
provides no grant. Use a new Job named `Lab inventory maintenance (restricted)`
targeted to agent:cog above JOB12, a fresh manual run above RUN54, a new task
and a new assignment state directory. The operator must verify the paired
ReFactory preview and approve the exact root marker. Existing export repair
and retest markers cannot select this contract.

Stage the original availability.py and the exact commissioning result files
as control.json and baseline.json under the root-controlled maintenance-TASK
directory. The runtime checks all three digests. Only the current module,
functional requirements, bounded observations and attempt metadata reach the
tool-free draft call. The operator retains the guide, independent tests and
diagnosis. The worker binds the unchanged inventory program separately.
A revision never updates the source Job, product repository or live stock.

The runtime checks the authenticated packet against the submitted grant and
recomputes the score against the control. An unverified receipt cannot settle.
A verified failure can finish a Job. To earn one successor, the remaining
failure set must be nonempty and strictly smaller, the original cases must
still pass and the next full call must fit the aggregate budget. At most
three attempts, 900 seconds and 250000 micro-USD of cognition are available.
With two initial defects the strict progress rule permits at most two drafts.
A pass leaves release blocked. Missing delivery requires operator review.

Run the paired offline check with both checkouts importable and
`RF_ADMISSION_PAIR=1 python3 -B -m unittest tests.test_availability_repair`.
The test uses synthetic data, a simulated provider and a simulated engine.
