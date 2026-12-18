# Provider expenditure

Use the local console to see what the runtime spent on hosted calls. These
commands read local records without invoking a model or changing a budget.

| Command | Scope |
| --- | --- |
| `cost budget` | Current daily threshold, ledger coverage and reason routine work is blocked |
| `cost` | Today across process restarts, grouped by origin and role |
| `cost session` | This process, even across midnight, within retention |
| `cost jobs` or `cost jobs 7` | Jobs ranked by known USD, with distinct Run counts and average known USD per Run |
| `cost job JOB21` | Retained Runs of one Job, newest Run ID first |
| `cost run RUN1423` | One JobRun by episode, role, provider stage and status, with summed call durations |
| `cost models` or `cost models 30` | Provider, requested model and role ranked by known USD |
| `cost history 7` | Daily totals for the last seven calendar days, newest first |

Windows accept 1–90 days, including today. Jobs and models default to today.
For example, compare the last two **complete** dates in `cost history 7`.
If spending rose, check `cost jobs 7`, then inspect individual Runs of the
largest Job. A higher daily total could reflect more Runs or higher cost per
Run. The Job average includes only Runs with recorded calls in the window,
including partial Runs. Days without retained charges are omitted. A missing
day can mean downtime, missing data or no activity. Output is capped at 50
groups except for daily history. Totals cover the full selection.

## Optional daily allowance

Set a nonnegative USD amount in the existing runtime table and restart.
This example is illustrative. Omit the key for reporting only.

```toml
[runtime]
daily_usd = "1.00"
```

Check `cost budget` locally. Successful expenditure inspections also include
`runtime_budget_today` when enabled. All recorded origins for this profile
in the same ledger count once across sessions until local midnight.
Simulation also needs its separate research allowance.

At or above the threshold (including zero), the runtime blocks new manual
Job starts and work, simulation grants and ordinary startup reviews. It
defers due schedules under existing slot rules, automatic continuations,
procedure trial attempts and due temporal claims. A blocked startup offer
expires. Ordinary goal observations can be suppressed. Existing episodes
can finish, including concurrent ones. Direct operator interactions, startup
preparation and initial power, thermal and memory warning responses remain
available and can increase spending. This is a soft threshold for routine
activity. It cannot enforce an invoice maximum.

With a threshold set, missing ledger access or an unpriced call (including
a failed provider request) also blocks routine admission. Check the reason
before raising a limit. Unpriced records count for their local day. Missed
writes block for the session because they cannot be recovered from the
ledger. Restarting cannot restore missing charges. A new ledger or profile
does not inherit previous usage. Use provider controls for billing limits.

## Reading the numbers

- Known USD combines provider-reported amounts and estimates. A reported
  amount (including zero) takes precedence over an estimate. Each call keeps
  its original amount and pricing catalog identity across price changes.
  See [run history](run-history.md) for pricing and usage semantics.
- Unpriced calls can raise the actual bill. Failed and cancelled calls may
  still carry charges. Each retry or fallback reported by an adapter counts
  separately. Token and character totals sum available fields only. A dash
  means there were no values for that field. Cache reads and writes are
  subsets of input tokens.
- The ledger covers instrumented cognition and vision attempts and successful
  hosted speech synthesis. It excludes uninstrumented services, SMS fees,
  electricity, local compute and offline benchmarks. Compare with provider
  invoices for actual billing.
- `startup` covers provider prewarming. `runtime_ready` identifies Jobs
  triggered by startup. Other origins include the trigger name, scheduled
  work, manual Jobs, simulation, procedure trials, operator interactions and
  autonomous initiative. Calls outside a known scope appear as background.
  Isolated procedure comparisons forward charges while keeping their own
  process metrics, so session costs can exceed the shutdown summary.
- Simulation cognition appears once here. The separate
  [simulation budget](simulation.md#daily-research-budget) still controls
  admission and accounts for CPU and wall time. Do not add its USD figure to
  the ledger. The cost commands impose no spending limit.

## Storage and retention

The CLI opens `expenditure.sqlite3` under the run history root (normally
`data/runs/`) and commits each record independently. Collection starts with
the first enabled launch. Earlier summaries are never imported. A charge
uses its recording date in the configured runtime timezone. Changing zones
does not move past charges. Reports filter by profile ID. Job and Run queries
also use a hash of the resolved Jobs database path. If replacing a database
with unrelated Jobs, use a fresh path or state directory to avoid reusing IDs.
Job names come from the current catalog.

The database contains timestamps, process and work identifiers, provider
and model labels, stages, usage, duration, status and pricing metadata.
It omits prompts, responses, media, error bodies and credentials. Protect
the state directory as operational data. Retention is independent of run
directories. Set `EMBODIED_COST_RETENTION_DAYS` to 1–365 (default 90).
Pruning runs on open and periodically during writes, keeping the newest
50,000 records across profiles at each cleanup.

Missing run history, invalid retention or database setup failure leaves
reporting unavailable. A failed write logs a warning and the current session
reports missed writes. A crash can also leave a gap. Past gaps cannot always
be detected after restart. Accounting failures do not block agent work.

## Asking the agent about spending

When the CLI opens the ledger, operator dialogue can use
`inspect_expenditure` immediately. For example, try the following question.

```text
ask Compare my Jobs' spending over the past seven days. Inspect recent results for the most expensive Job. What value can you substantiate, and what remains unknown? Make no changes.
```

Each inspection uses one existing acquisition slot. A useful two-read sequence
is `inspect_expenditure` followed by `inspect_recent_job_results` for one Job.
Compare the Run IDs and dates before linking results to a spending window.
A cost ranking alone cannot establish which work was worthwhile.

All four fields are required. Use numeric IDs and null for unused fields.

```json
{"scope":"jobs","days":7,"job_id":null,"run_id":null}
```

- `overview` groups all recorded spending by origin and role. `jobs` ranks
  Jobs in the current catalog, `models` ranks providers and models by role,
  and `history` compares days. Each takes 1–30 local calendar days including
  the partial current day.
- `session` covers the current process. `job` takes a job_id to compare Runs,
  and `run` takes a run_id to break down one Run. These three use null days.
- Daily history returns up to 30 dates. Other scopes return up to 12 groups.
  Totals cover all matching records. Check `groups_truncated`, days with records,
  unpriced calls and missed writes before drawing conclusions. `no_records`
  means the selection has no retained evidence. Provider calls made while
  answering can change later totals.

Ordinary Jobs need [shared reads](job-shared-reads.md) and a live work
binding. General initiative, simulation and isolated procedure experiments
do not receive this capability. It supplies aggregate metadata only and
grants no new authority to change budgets, Jobs or schedules. No report is
automatically injected into prompts and no new recurring work is scheduled.
