# Offline software handoff (MIRA-070 Stage 3A)

Can an authorized occurrence receive the right failure once, even if the
acknowledgement is lost? This deterministic test uses a virtual application,
its actual Job/task/goal checks, filesystem workspace, SQLite Job store,
startup reconciliation and terminal report. Everything lives under a temporary
directory. No model, provider request, candidate process, Podman, worker
socket, production schema, agent tool or deployment setting is involved.

## Run the contract tests

From the repository root in the [development environment](startup.md):

```sh
python -B -m unittest -v tests.test_software_handoff
```

The checked-in source is a synthetic comment. Its digest is recorded separately
from the original source. To repeat locally with an existing private copy of
JOB8/RUN42 instead, supply its path below. This reads the file as data and
verifies its digest before using a temporary copy. Keep that source private.

```sh
python -B - /path/to/preserved/inventory.py <<'PY'
from pathlib import Path
import sys
import unittest
from tests.test_software_handoff import InventoryHandoff
from tests.software_handoff import digest, RUN42

with Path(sys.argv[1]).open("rb") as stream:
    source = stream.read(11640)
if digest(source) != RUN42:
    raise SystemExit("Expected the original JOB8/RUN42 inventory.py")
InventoryHandoff.source = source
unittest.main(argv=["handoff", "-v"])
PY
```

## What passes

The fixture normalizes the previously observed baseline-001 failure for the
[COG-002 order](https://github.com/noog6/ReFactory/blob/f6dfb20/factories/software/orders/COG-002/README.md).
The developer self-test and same-file export returned zero. CSV replaced
the disposable SQLite database and lookup on reopen returned two. The
scripted consumer must retain that failure and block release. Completing
the review does not establish that the software passed. Neither invocation
above reruns those operations or measures Cog's judgment.

- The historical source is JOB8/RUN42. A new local JOB8 occurrence owns
  the request. Its task, profile, version, order, probe, suite and image
  are fixed by the fixture. A digest of that request and a separate attempt
  ID bind the response. The model cannot supply identifiers or commands.
- A private SQLite reservation precedes submission to a second test database.
  Duplicate calls resolve by lookup. A missing acceptance stays unresolved.
  The substitute saves the exact snapshot and returns only the recorded case.
  Changed observations, extra fields, wrong identities and incomplete cleanup
  withhold the report. An edited workspace invalidates current use.
- The restart test backs up the running Job database before graceful teardown
  and boots a fresh application on that copy. Both test ledgers reopen from
  disk. Startup interrupts the old run. A later JOB8 occurrence may inspect
  historical evidence but cannot reuse the grant or complete itself from it.
  Another Job cannot retrieve the result.

## Boundary for Stage 3B

The single-order stores and exact fixture comparison are test doubles.
They assume trusted private databases and cannot authenticate a live peer
or resist a fabricated byte-identical response. Passing proves the scripted
handoff contract only. A live implementation still needs explicit scoped
admission, authenticated transport, independent observations outside candidate
control, accounting, cancellation and recovery on the actual host. Preserve
the baseline and require a new authorization for any live replay or revision.

## Controlled live replay (Stage 3B)

The [ReFactory commissioning procedure](https://github.com/noog6/ReFactory/blob/main/factories/software/handoff.md)
defines the matching Linux worker, reviewed hashes, permissions, operator
grant and recovery commands. Both components and explicit host provisioning
are required. The offline tests above remain separate.

For the dedicated Cog profile only, start a fresh manual JOB8 occurrence.
Before working it, provision the exact grant and listener. An absent grant
leaves ordinary work in place. Check the marker before issuing job work.
With the grant present the restricted branch replaces ordinary initiative
for that episode. It requires a manual origin and invocation, no assignment,
simulation or procedure experiment, agent:cog target, completed JOB8/RUN42,
a live binding and the complete original inventory.py. An invalid grant
fails the review. No tools, shell, commands, source text or paths are
accepted from the model. Cog may decline or choose inventory-baseline-v1.
An inspection instead retrieves the original attempt directly.

The operator's canonical JSON binds the owner and reader runs and tasks,
original hash, worker, probe, image and expiry. The socket peers must be
the dedicated Cog and worker UIDs. The runtime rechecks authority before
sending and before reporting. SQLite reserves the sole allocation before
contact, even if connection fails. ReFactory separately consumes its sole
allocation before launch. Keep both stores across restarts. The normalized
receipt includes worker request digest, attempt and owner, outcome,
cleanup and, when available, wall and reported child CPU seconds. Usage
is descriptive. There is no refund or automatic retry. Model calls stay
under Job accounting. Cancellation closes the connection. Reconcile
uncertain cleanup on the worker before drawing conclusions.

A new reader requires a fresh operator grant referencing the original
reservation. It can report historical evidence only. The prior occurrence
stays interrupted or failed. A stale source, conflicting receipt, incomplete
cleanup, missing evidence or unexpected result blocks a current verdict.
A completed assessment records a **blocked** product. Compare Cog's prose
against the machine facts before accepting the integration. The model's
assessment is unverified commentary. No automatic code correction,
release, delivery, scheduling or extension of the grant follows.

Run `python -B -m unittest tests.test_software_replay tests.test_software_handoff`
for local coverage with a scripted backend and no worker execution.
