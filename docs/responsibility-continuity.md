# Responsibility continuity

A Job is a standing responsibility. A JobRun records one occurrence. A
conversation can publish work in the same workspace after a run stops.
Check all relevant sources before reporting that nothing changed.

## Where to look before building another feature

| Need | Operator dialogue | Ordinary Job work | Contract |
| --- | --- | --- | --- |
| Identify responsibilities | Standing sample, then inspect_job_catalog for a page or exact Job | Bound Job, optional shared discovery | [Jobs](jobs.md) |
| Recover results | inspect_job_result or inspect_recent_job_results | Previous terminal summary on first work decision, optional shared reads | [Shared reads](job-shared-reads.md) |
| Discover work between runs | Root file hints on requested catalog pages | Same hints for the bound Job | [Workspace](job-workspaces.md) |
| Verify content | workspace_read or workspace_read_many within the configured budget | Own workspace_read, optional shared reads for another Job | [Workspace](job-workspaces.md) |
| Reuse a claim | Explicit search_findings and optional cue-based selection | Latest eligible same-Job claim and deliberate search_findings | [Findings](findings.md) |
| Recover a decision | Check authorized request and history evidence early | A relevant artifact or prior result may record it. No new access to operator conversations | [History](conversation-history.md) |
| Preserve an open question | Inspect or administer through the console | Opt-in Focus carries one question. A blocked question schedules nothing | [Focus](job-focus.md) |
| Improve a method | Review versions and inspect supply through the console | Approved per-Job procedures where enabled | [Procedures](job-procedures.md) |
| Retain a personal fact | Deliberate recall subject to tool stage and admission policy | Check the actual offered tools | [Memory](persistent-memory.md) |
| Revisit multiple Jobs | Check the active profile and allowed evidence | Existing scoped rotation requires shared access and a source plan | [Reflection](reflective-continuity.md) |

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

When adding a capability, document the existing source, reader, permission
boundary and test here. Prefer a regression fixture over a new deployment
mode. Revisit temporary mechanisms when their owner can demonstrate stable
benefit or retire them.
