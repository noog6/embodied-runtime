# JOB8 revision submission · COG-027 Stage 4A

The [RUN42 handoff](software-handoff.md) is permanently scoped to a known
failure. Its one-use allocation and receipts remain intact. The next Job
must preserve different source bytes without granting execution merely
because a document exists.

[prepare](../embodied_runtime/jobs/inventory_revision.py) is an offline
producer with no dispatch hook. Its caller supplies a captured live binding
and expected workspace version. It checks the Cog profile and JOB8 target,
a new run after RUN45, task identity and workspace authority before and
after reading. It bounds the read to 16 pages and 64 KiB of UTF-8. Character
offsets must join exactly and the assembled bytes must match the version.
This is a point-in-time snapshot. A later edit requires a freshness check.

The frame is sorted compact JSON, LF, then exact inventory.py bytes.
It binds inventory-revision-v1, COG-002, Cog JOB8, owner run and task,
RUN42 baseline digest, fixed path, revised digest, byte count and
inventory-export-v2. The SHA-256 of the entire frame identifies a submission.
The shared fixture uses 16,001 accented e characters followed by LF. Both
repositories assert the same frame hash. No application code is executed.

See [ReFactory intake and independent acceptance](https://github.com/noog6/ReFactory/blob/main/factories/software/revision.md).
The future broker must independently validate the grant and owner, pin the
actual harness and image, reserve an attempt before sending, verify the stored
snapshot acknowledgement and check live authority before dispatch and use.
Conflicting evidence must fail closed. Preserve late receipts as history.
An interruption never implies permission to submit again. Keep model text
separate from controller facts. No additional Job tools or configuration are
installed by this change.

Run `python -B -m unittest tests.test_inventory_revision tests.test_software_replay tests.test_software_handoff`.
