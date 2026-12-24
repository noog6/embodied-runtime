# Job Workspaces

## Report snapshots

An operator may retrieve one exact logical Workspace path as a retained report.
Containment, no-symlink, regular-file, and Job ownership checks remain enforced by
`JobWorkspaceStore`; physical paths are never model-facing. Retrieval reads the
whole UTF-8 artifact up to the explicit 8,000-character report-delivery limit.
Larger artifacts are rejected rather than truncated.

The returned volatile reference binds the exact text and its `content_version`.
Later replacement or append operations do not change that captured snapshot, so
delivery means “retrieve version X, inspect version X, deliver version X.” The
snapshot and reference are discarded after the operator cognition episode and are
never persisted in the Workspace or Jobs database.

Phase 7B implements one durable Workspace for each durable Job. Every occurrence
of a Job uses the same Workspace; a Workspace is not owned by a JobRun. An
artifact is a bounded regular text or JPEG/PNG image file identified by its canonical
Job-relative logical path. Artifact identity does not involve database rows or
artifact IDs.

When Jobs persistence uses `data/jobs.sqlite3`, the runtime derives the hidden
physical root `data/jobs-workspaces/`, using the database stem plus
`-workspaces`. `JOB7/` beneath that root belongs to Job 7. The shared root is
created during application composition, but Job directories and artifact parent
directories are created lazily by writes. Reads and listings create nothing.
There is no independent Workspace configuration flag or root override.

## Containment and limits

Logical paths use `/`. File paths must be non-empty and directory listings alone
may name the root with an empty string. Absolute, drive-qualified, UNC,
backslash-containing, repeated/trailing-separator, `.`/`..`, NUL/control,
overlong, and over-deep paths are rejected rather than rewritten. Unicode
spelling is preserved. The Linux implementation walks verified directory file
descriptors with no-follow operations. Symlinks at every level, special files,
and multiply-linked artifact files fail closed. Physical paths are never part of
the public result.

The fixed safety ceilings are:

| Limit | Value |
| --- | ---: |
| Logical path | 240 UTF-8 bytes |
| Path component | 100 UTF-8 bytes |
| Path depth | 8 components |
| Returned read | 16,000 Unicode characters by default, [up to 32,000](configuration.md#per-service-dialogue-and-workspace-limits) |
| One write request | 128 KiB encoded UTF-8 |
| One text artifact | 256 KiB |
| One image artifact | 4 MiB (4,096 per dimension; 4,194,304 pixels) |
| One listing page | 100 entries |
| Workspace regular files | 128 |
| Workspace artifact bytes | 8 MiB |

Listings are deterministic, one-level, and cursor-paginated. Reads use Unicode
character offsets, strictly decode the entire bounded artifact, and return the
total and next offsets. Stored and returned `content_version` is the lowercase
SHA-256 digest of the exact bytes.

Malformed paths raise `WorkspaceValidationError`. Valid requests that exceed a
write-request, artifact, file-count, or total-content ceiling instead raise the
distinct bounded `WorkspaceQuotaError`.

## Mutation and durability

The substrate supports `create`, `replace`, copy-on-write `append`, and
`upsert`. Their artifact-specific semantics are:

- `create` requires absence and conflicts if the artifact exists;
- `replace` requires presence and reports not found if the artifact is absent;
- `append` extends an existing artifact and reports not found if it is absent;
- `upsert` writes a complete artifact, creating it when absent or replacing it
  when present.

`upsert` is useful for durable baselines and current-state summaries rewritten
across runs but potentially uninitialized on the first run. It avoids spending
an acquisition merely to discover whether a complete durable working artifact
has already been initialized. This is specifically a complete artifact
create-or-replace operation, not a broader database-style facility.
The live runtime has no file deletion, move or rename operation. Text is
strictly UTF-8 encoded and embedded NUL and unencodable surrogates are rejected.
CRLF, lone CR, whitespace, and trailing newlines are preserved exactly. File
extensions carry no semantics.

Writes stage complete bytes in an unpredictable, exclusive, exact-grammar
reserved temporary sibling, fsync the staged file, atomically publish, and
fsync the containing directory. Create uses Linux `renameat2(RENAME_NOREPLACE)`
so no-clobber publication and removal of the temporary name are one atomic
operation; replacement uses atomic rename. Missing-artifact `upsert` uses the
same no-clobber publication, while existing-artifact `upsert` uses the same
destination revalidation and replacement publication. Thus a destination that
appears concurrently conflicts rather than being overwritten. Quotas are
checked through the same contained traversal before publication. A failure before
publication leaves the destination unchanged. If directory fsync fails after
publication, `WorkspaceDurabilityError` truthfully reports `published = true`
and `durability_confirmed = false`; it does not claim rollback.

Ordinary failed creates and missing-path upserts best-effort remove only the
exact empty parent and Job directories created by that attempt, in reverse
order. They never recursively
delete or remove pre-existing directories. Abrupt process death may retain an
empty structural directory, but artifact publication remains old-or-new.

No `expected_version` is required, and there is no revision history or general
provenance ledger. Text artifacts do not durably identify their originating run.
Runtime-saved images carry one version-bound capture/storage record; see
[bounded Workspace images](workspace-images.md) for its meaning and failure semantics.

## Authority and meaning

The console offers read-only `job files JOB<n> [directory]` and
`job file JOB<n> <logical-path> [offset_chars]` inspection. It uses the same
bounded store and exact existing Job check.

[Root hints](responsibility-continuity.md#one-source-two-views) help both
ordinary Job work and explicit operator catalog inspection discover recent
files. They contain names and times only. Read the selected content to
verify its version.

During explicit operator dialogue, cognition may request read-only workspace
acquisitions: `workspace_list(job, directory="", cursor=null)` lists one
non-recursive directory, and `workspace_read(job, path, offset_chars=0)` reads
at most 16,000 Unicode characters by default. The Job selector is exact `JOB<n>` or an exact
Job name after surrounding whitespace is trimmed. Name comparison is
case-sensitive Unicode code-point equality, never substring, fuzzy, semantic,
vector, or temporal matching; duplicate exact names return bounded ambiguity.

For several known files, use `workspace_read_many` with a Job per file.
The schema keeps the configured episode ceiling stable while offered.
The current `acquisitions_remaining` can be smaller. The executor rejects
oversize batches against that smaller allowance before reading any file. The executor also accepts legacy
`{job, paths}` requests for a single Job.

```json
{"files":[{"job":"JOB2","path":"roadmap.md"},{"job":"JOB3","path":"review-synthesis.md"}]}
```

Supply two through the remaining acquisition count (at most six) distinct
selector/path pairs. Selectors are trimmed. Use the same selector consistently
for cache reuse. The runtime checks the entire plan for shape, selector
syntax, duplicate pairs and logical path validity before any file reads.
A refused plan uses one bounded decision and zero acquisition slots.
Check the one-based failing item and correct the request if still offered.
Never use a parent path to select another Job.

After validation, each first page follows the ordinary operator read path
in order, including Job resolution, access checks and cache reuse. Every new
attempt costs one acquisition, even if a Job or file is missing. Other valid
items can still succeed. Check each independent snapshot for status, version
and truncation. Use `workspace_read` with the returned offset for later pages.

The preflight rejection reaches the next decision and bounded session tool
outcomes. The runtime log records the reason and zero reads started, plus
the item, requested numeric Job ID (or `by_name`), path length and path issue
when available. Search retained run evidence for `op=read_many` when offered.
A requested Job ID does not establish that the Job exists. Path diagnostics
distinguish a parent component without recording raw arguments or rejected
paths. A log entry cannot reconstruct exact filenames. History visibility
and working-memory retention remain bounded.

These tools share the operator budget (two acquisitions by default) and existing
identical-call reuse. They are acquisitions, never effects. They are available
only when both Jobs and Workspace persistence exist and are absent from general
autonomous initiative, notification attention, and non-Job temporal follow-up.

### Finding and changing text

The following tools use one exact operator-selected Job (`job`) or the current
Job binding, where supplying a selector is rejected. They are unavailable for
general autonomous work, simulation and procedure experiments. The shared-read
policy grants no cross-Job search or edit. There is no shell or arbitrary host access.

- `workspace_glob(pattern)` matches relative file paths recursively. Patterns
  are case-sensitive and `*` spans directory separators.
- `workspace_search(pattern, query)` returns literal case-sensitive text hits
  with a character offset, short excerpt and file version. A match may span
  page boundaries. Both discovery tools stop at 24 hits, 64 listing pages
  or 128 files. Narrow the pattern or query when truncated. Results describe
  individual snapshots. A partial scan cannot establish absence.
- `workspace_range(path, offset_chars, max_chars)` reads a smaller slice within
  the configured page limit. Use a zero-based Unicode offset. Both operator
  and Job offers advertise the effective maximum for this application. A
  noninteger, zero or oversized length returns `invalid_max_chars` with
  `configured_page_chars`. Invalid offsets return `invalid_read_offset`.
  Rejected reads still consume their ordinary acquisition slot.
- `workspace_diff(path, expected_version, old_text, new_text)` previews a single
  exact substitution with bounded before/after fragments and a proposed digest.
  It consumes a read. Publication can still fail after a preview.
- `workspace_edit` takes the same arguments and consumes a write effect.
  Supply the full content version obtained from a read. The old text must be
  nonempty and occur exactly once, including overlapping matches. Empty new
  text removes that span. Each argument is bounded at 32,000 characters.
  The runtime validates the edited artifact against storage quotas and checks
  the original bytes again on the normal atomic publication path. Re-read
  after a conflict. An indeterminate durability result requires inspection
  before another mutation. Job continuation cannot chain write and edit.

The existing operator write authorization applies equally to edits.
A shorter requested character ceiling applies to the replacement fragment.
Report delivery retains its separate size limit.

### Reading a long document

Use `workspace_read` at the returned `next_offset_chars` for a full next page.
For example, after 16,000 characters of a 25,332-character roadmap, offset
16,000 returns the last 9,332 characters at the default limit. No length
estimate is required. Offsets count Unicode characters, not file bytes.

Within an operator or ordinary Job episode, a successful nonzero-offset
`workspace_read` or `workspace_range` is checked against the most recent
successful local page of that Job and path. A version mismatch withholds
the new content and returns `workspace_version_changed`. Discard the old
pages and start again in a fresh episode. No snapshot is locked. A first
read at an arbitrary offset has no prior version to check. Across episodes
verify the version again before combining pages. Shared reads keep their
separate access policy.

If the available reads cannot establish coverage, report the missing range
in the handoff. Avoid appending repeated notes about the same incomplete
read. This is guidance for the agent. Paging grants no extra reads, writes
or automatic continuations.

### Whole documents and appends

The same explicit operator-dialogue projection offers
`workspace_write(job, path, mode, content)`, with strict `create`, `replace`,
`append`, and `upsert` modes and a 32,000-character model-facing ceiling. It is
available only when Jobs and Workspace persistence both exist and is never an
acquisition. The current request must explicitly request or
clearly authorize the durable write; cognition must not take notes proactively,
invent a destination, or create a Job. The finite operator grammar permits one
such published effect per episode, including after ordinary acquisitions.

For a shorter draft, include `max_chars=7500` in the operator message. The
runtime also recognizes “maximum of 7,500 characters”, “no more than”,
“at most” and “up to” with a character count. The smallest recognized
ceiling anywhere in the message applies to the submitted text, including
an append fragment. Avoid quoting unrelated limits. A target such as “aim
for 4,500 characters” alone is advisory. The UTF-8 byte quota still applies.
An over-limit draft is rejected before publication. One additional decision
may resubmit only to the same resolved Job, path and mode. There is no
automatic retry of a failed, uncertain or published mutation.

Confirmed publication triggers one bounded read of that path outside the
model's acquisition cache. The receipt gives submitted characters, byte size,
mode and version. A matching version also supplies total characters.
`content_match` verifies the complete stored text against the submission.
For append, `version_match` checks the resulting version only. A changed
version, unavailable read or unverified content leaves verification incomplete.
Readback never returns existing prose to the model. Storage verification
cannot certify that the submitted prose ends cleanly or fulfills the task.

Bounded Job work has a separate authority path. Its provider-facing
`workspace_list(directory, cursor)`, `workspace_read(path, offset_chars)`, and
`workspace_write(path, mode, content)` schemas contain no Job selector. The
harness derives the owner only from the exact current running
Job/JobRun/Task/ActiveGoal binding and revalidates that binding before every
operation. Extra owner arguments fail strict validation, so one Job-work episode
cannot name another Job's Workspace through these owner-derived tools.
An independent opt-in [shared-read policy](job-shared-reads.md) offers distinct
`shared_workspace_list(source_job, directory, cursor)` and
`shared_workspace_read(source_job, path, offset_chars)` acquisitions. It never adds
a source selector to writes or transfers execution authority. Each read captures
its own version; multiple reads are not an atomic cross-file snapshot.

Job-work lists and reads share the ordinary acquisition budget. An unused read tool may qualify for [verification](responsibility-continuity.md#one-optional-verification-read). One `workspace_write` or `workspace_edit` consumes an existing semantic-effect
opportunity and participates in the existing continuation ceiling; it adds no
edit loop or Workspace-specific budget. Manual, scheduled, and automatic
continuation work all use this same bounded episode path and exact binding.

Create rejects an existing artifact; replace and append report a missing
artifact rather than creating one; upsert atomically creates or replaces a
complete artifact without adding an acquisition. Only an applied, published,
durability-confirmed result supports an unqualified success acknowledgement. Rejection or
unavailability does not prove a change. An indeterminate published result means
the artifact may already have changed but durability was not confirmed, so it
supports neither confirmed durable success nor confirmed failure.

There is no model-facing file deletion, move or general batch write, and no
general autonomous Workspace access. A Workspace write neither
admits persistent memory nor creates or modifies a JobRun, Task, progress, or
immutable terminal result.

Workspace text is authored working material, not runtime or sensor evidence,
BRD evidence, persistent memory, Job progress, semantic continuity,
configuration, or a JobRun result. Durability certifies neither truth nor
freshness. A note saying that a current temperature is 21 C proves only what the
note contains; a current-world claim still needs fresh supported evidence.
`JobRun.result_report` remains separate immutable terminal historical work
product and is not replaced by an artifact.

Structured acquisition results distinguish these authority classes: Job
identity, logical paths, entry kinds, byte sizes, content versions, modification
times, pagination/read offsets, and retrieval time are runtime-observed storage
metadata. Artifact text is `authored_working_material` with
`content_authority=non_authoritative`; cognition should attribute it as what the
Workspace artifact says rather than as a fresh observation.

During Job outcome evaluation, list/read results are rendered separately as
non-authoritative Workspace context and their acquisition ordinals are excluded
from committed Job-progress bases. Other authoritative acquisitions keep their
original ordinals. An applied Workspace write remains effect evidence that the
artifact mutation occurred, but not evidence that statements in it are true.
Workspace material is never preloaded as semantic continuity.

For an ordinary Job, the outcome evaluator receives the first 1,500 characters
of each of at most two published, durability-confirmed text submissions in
that episode, including logical path, mode, version and truncation. Append
shows just the addition. This lets the evaluator check a short deliverable
against its assignment without a second acquisition. A prefix cannot verify
the missing suffix. The preview reflects submitted text at write time and
cannot establish current file contents. Failed, rejected and indeterminate
writes yield no preview. The runtime clears previews when the episode exits.
They add no evidence basis and do not replace a required terminal report.

Workspace content survives JobRun terminal states, Job disable/enable,
application shutdown, and application restart. Reopening it does not restore or
create a Task, ActiveGoal, WorkingMemory, readiness state, semantic continuity,
progress, or JobRun.

## Image workflows

[Bounded Workspace images](workspace-images.md) documents `workspace_save_image`,
`workspace_load_image`, `interpret_image`, existing capture/delivery reuse,
Pillow validation, atomic inode provenance, unchanged shared budgets, and exact
post-merge operator commands. Images are never decoded by text tools, and image
snapshots retain their exact version even after the logical artifact is replaced.

Operator image saves require the standalone `save image {"job":"JOB7",
"path":"photos/frame.jpg","mode":"create"}` request. The runtime locks the
resolved Job, path and mutation to that live episode; prose, previous consent and
model-supplied intent do not authorize an image write. Job-work authority is
unchanged. See [the complete authorization grammar](workspace-images.md#operator-save-authorization).

## Verified edits and capacity

`job files JOB<n>` and `workspace_list` in operator dialogue and ordinary Job
work include a whole-workspace usage snapshot. The same recursive accounting
used during publication returns used, limit and remaining regular files and
bytes, including nested artifacts and images. It is independent of the page
or directory shown. An unavailable count is unknown. The snapshot does not
reserve space. Host free space says nothing about the remaining file slots.

A single `workspace_edit` now compares all stored bytes after publication.
`readback` can be `content_match`, `version_changed` or `unavailable`.
Even a match cannot certify the interpretation of the text or prevent later edits.

In operator dialogue, authorize each destination explicitly. For two to four
existing text files of one Job, `workspace_edit_many(job, edits)` accepts a list
of distinct `path`, `expected_version`, `old_text`, `new_text` objects. The sum
of replacement lengths must fit the single write allowance. The runtime
previews every substitution before publishing anything, then rechecks each
version on publication. This is one effect with individually atomic file
updates. Each file has its own receipt. There is no cross-file transaction.
A publication failure, uncertain durability or failed readback stops the batch.
Inspect the per-file outcomes and current versions before resuming only the
unfinished work. An untouched item was never attempted for publication.
Scheduled Jobs still use one-file operations.

For routine observations, prefer the JobRun report when the assignment permits.
Consolidate useful changes into a versioned baseline and reference exact runs.
Review retention requirements and referenced paths before moving records.

## Offline archive and restore

Stop the runtime and all other writers. Use the same account as the service.
Back up the workspace and its archive together. This operator CLI moves one
root text file of the same Job using an atomic no-overwrite rename. The archive
is a sibling of the workspace root with suffix `-archive`, outside model access.
It has the same per-Job quotas. Moving a file frees one active slot but no
host disk space. References to that path become unavailable until restoration.
No image, nested path, automatic expiry or deletion is supported.

Use the version from `job files`. The default only verifies the source.
Run the second command only after checking the source and authorization.
The third reverses the move if there is room and the path remains vacant.

```sh
python -m embodied_runtime.workspace_archive archive data/jobs.sqlite3 16 record.txt "$VERSION"
python -m embodied_runtime.workspace_archive archive data/jobs.sqlite3 16 record.txt "$VERSION" --apply
python -m embodied_runtime.workspace_archive restore data/jobs.sqlite3 16 record.txt "$VERSION" --apply
```

If directory sync or destination verification fails after the rename, inspect
both locations before retrying. Keep the printed version with the backup.
