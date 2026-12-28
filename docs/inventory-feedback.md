# JOB8 inventory feedback · MIRA-072 / COG-027 Stage 4C

## Review contract

[Revision capture](inventory-revision.md) pins source bytes. The
[ReFactory worker](https://github.com/noog6/ReFactory/blob/main/factories/software/feedback.md)
owns independent observations. The offline [review adapter](../embodied_runtime/jobs/inventory_feedback.py)
requires an authenticated, completed inventory-feedback-v1 packet plus
number, task, source, submission and request from independent records.
Neither transport nor activation is provided here. Treat any exception
as unverified. A review reports historical evidence only.

Each failed check has a stable suite/case ID across revisions. Combine
it with the receipt request digest for an occurrence. Multiple cases
can share a cause. Preserve the developer self-test, lifecycle and all
nine observations even when no defects are listed. In the export triple
the last field is a lookup check. Minus one can denote an independent
postcondition failure. An absent sidecar appearing is one observation
even if it triggers three low-level flags. A 64-byte limit tests a
failed write, not sudden power loss.

| Severity (impact) | Priority (work order) |
| --- | --- |
| S1 critical, observed database damage | P1 address first |
| S2 major, failed product contract | P2 next |
| S3 moderate, failed developer check alone | P3 planned |
| S4 minor, reserved | P4 deferred |

These scales are independent, with suggested defaults. Prior CSV loss
is S2/P1. Reserved-path creation is S2/P2. Database loss is S1/P1.
Every failure blocks suite acceptance regardless of work order.
Use review(raw, **binding, priorities={"wal": "P1"}, sort_by="severity")
to rank by impact, or omit sort_by to rank by priority. The separate
product-owner mapping applies to failed cases in this review only.
Reject unknown IDs and values. Keep default priority, effective priority
and origin visible. A future operator surface must persist overrides
with author, scope and time separately. Never take them from model text.
No dashboard, persistence of overrides or Job action is installed.

## Boundary audit and remaining work

At 69dda69 the manual app route calls software.review, which verifies
the fixed RUN42 replay, consumes a global SQLite allocation and reports a
known failure. Its selected predicate and legacy storage must stay intact.
The Stage 4A prepare helper checks live ownership across reads but does
not reserve budget or establish that a later workspace still matches.
ReFactory 5ef0aee keys immutable submissions and execution directories
to task UUID. Reusing a task conflicts with a second revision.

- Use a separate durable assignment and attempt ledger. Bind the approved
  Cog manual JOB8 occurrence, task, goal, source version, suite, worker
  pins and expiry. Keep one real task per revision. Define bounded
  successor authority before enabling automated follow-through.
- Reserve locally before sending and reconcile the worker reservation
  before committing. Require a fresh source and owner check at commit
  and before presenting a result as current. Persist late receipts as
  history. Never relaunch to settle missing evidence. Require a separate
  read-only grant for another reader. Stop on cancellation, expiry,
  uncertain accounting or cleanup, no useful improvement, pass or limits.
- Proposed maximum three attempts under one allowance. A proposed USD
  0.25 cognition cap needs a conservative pre-call reservation including
  all provider calls and settlement of actual usage. Recorded spend alone
  cannot enforce it. Block admission on unknown bounds or pricing.
- Test stale owners, concurrent attempts, wrong request or suite, missing
  checks, disconnect, restart and replay with both repositories. Then
  separately commission before authorizing a correction. Cog may decline.
  The operator retains release, new spending, deployment and product decisions.

Run python -B -m unittest tests.test_inventory_feedback from the root.
