# Mira's first local motor experiment

This Linux pilot runs one fixed headless TARSBox experiment. The operator provisions
the dependency and starts a run or approves a campaign. The agent can inspect its prior reports, choose a
seed and candidate count, request a simulation and evaluate the result. The runtime
owns the model, search algorithm, limits and output location. No training server,
viewer, arbitrary Python execution by the model, servo connection or policy deployment
is involved. Normal startup creates no Job and imports no MuJoCo or NumPy.

## First run on the Pi

Use a quiet machine with adequate power. From the checkout with the runtime's
Python 3.13 virtual environment active, check the platform, install the CPU-only
dependency and replay the saved gait before trying a search.

```sh
python -c 'import platform,sys; print(platform.machine(), sys.version)'
python -m pip install --only-binary=:all: mujoco-core==4.0.1
python -m embodied_runtime.simulation
python -m embodied_runtime.simulation --candidates 4 --seed 7
```

The equivalent package extra is `simulation`. Binary-only installation avoids
an unexpected source build on the Pi. If installation fails, retain the platform
and pip diagnostics. The CLI prints one JSON report to stdout without opening
Mira's databases, starting cognition, or accessing the robot hardware backend.
Exit on an error and inspect the reason before scaling up.

Check the baseline against the saved 72.35 mm forward and −2.12 mm lateral
reference, with no fall, and compare with idle. Record wall time, CPU seconds,
worker peak RSS (KiB), simulated seconds per wall second, peak thermal zone 0
temperature when available, and maximum excess delay on a 50 ms asyncio timer.
The timer measures the parent event loop. Standalone timing cannot establish
service responsiveness. Repeat through a Job to measure the runtime under load.
The Job also records voltage snapshots when available. Measuring energy requires
additional instrumentation. Review memory headroom, temperature and concurrent
responsiveness on the Pi before increasing the budget.

## Inspect the protocol

In the normal agentic console, try this before starting an experiment.

```text
ask Inspect the capability catalogue for simulate_gait. If I replay with zero candidates and change only the seed, will that test different friction conditions? What changes if I request four candidates? Do not run an experiment.
```

The [catalogue](jobs.md#capability-discovery) accepts
`{"name":"simulate_gait"}` in one acquisition. It reads protocol constants,
tool bounds, configured resource limits and package metadata without importing
MuJoCo, loading the model or reserving a worker. Package metadata cannot
establish readiness. Check the current tool offer for execution authority.

For planning across contexts, try this read-only question:

```text
ask Inspect the simulate_gait capability catalog. Could an authorized campaign test an exact retained upright candidate against the baseline and idle? Explain which conditions are fixed, what you can do here, and what might block a new episode. Do not run anything or make changes.
```

The detail response separates three questions.

- **What does the runtime support?** `supported_strategies` and `adaptive`
  describe global search, refinement, validation and comparison in every
  context. A standard Run supports exploration and reference replay.
  An adaptive Run can also validate a compatible candidate by its same-Job
  Run and candidate ID at 0.70, 0.95 and 1.20. The validation example
  illustrates strategy fields only. The normal research fields are required.
- **What has the operator configured?** `campaign` summarizes this profile's
  mandate, mode, dates, earliest local time and claimed slots. A draft grants
  nothing. Reading an expired campaign leaves the stored record unchanged.
  A manual grant can have a different mode from the campaign.
- **What can I request now?** Check `offered_here`, `offered_protocol` and
  `offered_strategies`. In conversation the offer is empty, even during an
  active campaign. `parameters` then describes the standard reference schema.
  The daily research and runtime budget gates apply to new episodes. A busy
  worker, power state, host limits or missing dependencies can still prevent
  execution. Discovery does not exercise hardware or test readiness.

In standard mode or adaptive exploration, replay ignores the seed and
runs two nominal rollouts at friction 0.95. Adaptive validation and comparison
also use zero candidates, with seed 0 and explicit source selectors.
Search uses the seed solely to draw new oscillator parameters. All controllers
including the baseline and idle use both fixed training values, 0.80 and 1.10.
A four-candidate search therefore runs 15 rollouts including the two nominal
references and the final winner evaluation. `training_falls` counts controllers
disqualified for falling on at least one training surface. It cannot identify
the number of individual falls. The current interface has no friction override.

## Experiment ledger

Before a Job worker starts, the agent supplies an intent (explore or replicate),
hypothesis, success criterion and rationale for the seed, count and any repeat.
Each text field takes 1–200 printable characters. The runtime checks shape and
bounds. Review the scientific reasoning in the Job result.

For example, ask whether four new oscillators can outperform both references.
Choose a fixed seed for future comparisons. Declare success as an upright new
winner beating both nominal scores. A completed search with improved=false
is useful negative evidence for those inputs.

The Jobs database commits the plan before admission. A failed plan write blocks
execution. Each admission retry has its own numbered entry. The runtime records
completion with metrics and a Workspace path, refusal, cancellation, failure or
uncertain artifact durability. A missing outcome appears as unconfirmed, including
after interruption or a failed final database write. Check the artifact and Job
result before retrying. Completion here describes the simulation and artifact,
independent of the later Job assessment.

Each authorized occurrence receives its Job's five latest attempts at start.
Use `job simulation history JOB7` to see that window or append a specific Run ID
for older attempts. Earlier artifacts remain readable with `job file`. The
ledger starts empty on upgrade and excludes standalone CLI runs.

Across recorded completions for that Job, the runtime checks the worker and XML
digest, required engine version, candidate count and effective seed. Every replay
ignores seed. Matching inputs require explicit replicate intent. The check covers
exact configurations only. Partial overlap between searches with the same seed
and different counts is possible. A changed worker can also change the key even
when behavior is equivalent. The ledger grants no extra worker or scheduling
authority. Separate [daily limits](#daily-research-budget) apply to simulation Jobs.

## Candidate evidence

After a search, inspect a specific Run without launching another simulation.
Use the actual Run ID in both commands.

```text
job simulation candidates RUN42
ask Inspect the recorded gait candidates for RUN42. Compare the best upright sample with the baseline and explain which candidates fell, when and on which surfaces. Do not run another experiment.
```

The read-only tool `inspect_gait_candidates` takes a numeric `run_id` (42 in
this example). It consumes one acquisition. Operator dialogue can inspect any
recorded search. During authorized simulation work it can read only the bound
Job's searches. Ordinary Jobs have no such tool. Older reports, failed attempts
and zero-candidate replays have no candidate evidence. No records are backfilled.
The worker source digest changes with this upgrade, so an old input combination
can run again under the new experiment key.

The ledger stores at most 12 sampled controllers plus baseline and idle per
completed search. Each row includes named parameters, both training trials,
rank, selection reason and training score. Candidate numbering is one-based
within a search. For each friction, forward and signed lateral displacement
are in metres. A fallen trial's elapsed_s records when the control loop detected
the fall. Its endpoint includes any movement during the fall. The trial score
deducts absolute lateral drift and a one-metre fall penalty from forward travel.
One fall disqualifies the controller regardless of displacement, giving it
null training score and rank. Upright controllers rank by their worse score,
highest first. Ties follow baseline, idle, then sampling order. Only the selected
controller receives the final nominal test. Selection alone does not imply
nominal improvement.

The Workspace report, tool result and recent history carry a compact
`candidate_summary`. Its counts exclude both references and its score statistics
cover only sampled controllers upright on both surfaces. Empty statistics are
null. A controller falling twice contributes one disqualification and one fall
on each surface. The selected label can identify a reference. Full rows live in
the SQLite outcome and are available on demand. The standalone CLI prints them
directly. No trajectories or extra rollouts are collected.

## Autonomous research campaign

The pilot grants one simulation-only research opportunity per local calendar
day by default for 1–7 days. The agent chooses the seed, candidate count, hypothesis and
rationale under the existing protocol. The fixed objective is a 50% gain in
nominal forward distance minus absolute lateral drift relative to the saved
gait, without falling. A qualifying result stops further offers for review.
A score gain still needs independent validation. No servo command, controller
activation, automatic baseline replacement or new search strategy is included.

Use a running agent with initiative cognition, persistent Jobs and workspaces,
the MuJoCo dependency above and a configured daily simulation USD threshold.
Check the timezone, research limits and optional overall allowance first.
Creating a draft provisions or reuses the ordinary unscheduled motor Job.
Creating a draft alone grants no authority to run it.

```text
cost budget
job simulation budget
job simulation campaign create 7 14:00
job simulation campaign status
```

Review the printed mandate, Job ID, timezone, limits and protocol digest.
Only the operator starts a campaign. The following command authorizes paid
research within the existing soft thresholds.

```text
job simulation campaign start
```

Today is day one. HH:MM is the earliest time each day in the configured
timezone. Starting after that time makes today eligible immediately at the
next poll. The runtime must be running. There is no wakeup service.

For **hourly** opportunities, draft a separate campaign after the existing
one ends. For example, review the cadence, objective, timezone and limits
before issuing the separate start command.

```text
job simulation campaign create 2 14:15 --adaptive --hourly
job simulation campaign status
```

With this draft, day one opens at 14:15 local time. Each subsequent local
hour opens at minute 15, including 00:15 on day two. The window for launching
a worker closes at the next hour boundary. A worker already launched retains
the usual resource and midnight bounds. Starting late can use the current
window only. These are clock slots, so two starts can be less than an hour apart.
Polling, pause, downtime or a forward clock jump never queues missed hours.
An earlier or repeated local hour cannot replay a claimed slot, including
during daylight saving changes. A nonexistent spring hour is skipped.
Hourly cadence is opt-in for new drafts only. Legacy records remain daily.
The same simulation protocol, daily budgets and early success criteria apply.
The cognition threshold checks admission and an admitted episode can exceed it.

At launch, both daily and hourly campaigns allow passive standalone Goals
and unrelated parked Jobs with no active work. A live occurrence of the
campaign Job (even parked), another runnable Job, a standalone Task, busy
attention, operator contention or full capacity defers the campaign before
it claims the slot. See [admission diagnostics](jobs.md#admission-and-standalone-intentions).
The campaign receives only its own simulation grant.

During a busy period, a budget block or a failed power check, the runtime
can reconsider later that day. Check `deferred` for the latest local reason.
Changing the pinned simulation limits, timezone, worker or model, or changing
the assignment, disabling the Job or attaching a schedule prevents admission.
A campaign never grants authority to ordinary scheduled or manual Job starts.
When work begins on the built-in motor Job (exact name and assignment) without
a simulation grant, the runtime records a failed run before calling cognition
or launching a worker. Inspect `job result RUN<n>` for the reason and next step.
The run releases its slot without automatic retries or operator cleanup.
An attached ordinary schedule still needs removal for campaign admission.
Use `job simulation start` or an authorized campaign for a new experiment.
Temporary resource refusals on authorized runs retain their bounded retry policy.

```text
job simulation campaign pause
job simulation campaign resume
job simulation campaign stop
job simulation campaign report
```

Pause and stop request cancellation of active campaign work. Allow cleanup
to finish. Resume preserves the original deadline. Stop is terminal. The
deadline is exclusive at midnight following the last date, including paused
days. Missed days never accumulate. A finished campaign used its last slot.
Expired campaigns may have missed days. Neither state implies success.

The runtime records the local date (hourly mode adds `THH`) before creating a Run. A crash can leave a
claimed slot without a result. The slot remains spent across restarts.
Each slot allows one bounded Job episode, including at most one launched
worker. An incomplete episode is stopped without automatic continuation.
A refusal or interrupted attempt consumes that slot. Manual experiments
remain separate and draw from the same daily budgets. Existing unpriced-call
and incomplete accounting rules apply. No budgets are raised by a campaign.

The local report joins claims to exact JobRuns and experiment records.
Check the Run status separately from the experiment outcome. CPU and wall
totals cover completed experiments only. Use `job result RUN<n>` for the full
assessment, `job simulation history JOB<n> RUN<n>` for the recorded plan and
outcome, and `cost run RUN<n>` for provider charges. The next episode receives
recent simulation history and a bounded excerpt of the previous campaign
assessment as historical context. Save the report before creating a replacement
draft. Only the latest campaign per profile is kept in the Jobs database.
JobRun results and experiment records retain their normal lifecycle.

Hourly reports summarize each trial by slot and Run to keep the response
bounded. Look up individual Runs for full evidence. For an improved trial,
`nominal_gain_pct` compares its score with a positive baseline. In adaptive
mode use `target_met` to distinguish a validated win from nominal improvement.
On expiry, `missed_days` counts dates with no claim. For either cadence,
`first_blocked` records the first observed budget refusal per local date and
limit when an eligible offer is denied. That time can be later than the
threshold crossing. `shared_daily_usage` shows the simulation ledger for
claimed or budget-blocked dates, including other simulation work. Check
estimated and reported USD separately and inspect `job simulation budget`
for current accounting completeness.

## Research continuity

Use the motor Job's actual ID, for example:

```text
job simulation research JOB21
```

This local command is read-only and requires no model call. It works even
between campaigns. Each authorized simulation Run with prior attempts also
receives a snapshot at the start of the Run, alongside the latest five
attempts. A replacement campaign starts its own slot count and target
assessment. The research summary spans compatible manual and campaign
experiments for the same Job, including those from before this upgrade.

- `best_training` identifies the strongest sampled controller by its worse
  upright training score. It can be informative even when the baseline won.
- `best_nominal_gain` tracks selected new samples that improved on both
  nominal references. Its source (for example `RUN42/candidate_3`) stays
  available after older results leave the recent window. Its check remains
  null until that exact source appears in a matched test. A nonempty
  `failed_or_unproven_at` lists surfaces with a fall or no clear win.
- `best_across_checks` ranks both sides of recorded comparisons and single
  validations by worst score, requiring strict wins over both references
  on all three surfaces. This evidence alone never completes a campaign.
- `searches_since_best_gain` counts complete, rankable searches since the
  best nominal gain, or all such searches if there has been no gain.
  Replicated searches count. Replays, checks, incomplete candidate records
  and unsuccessful worker attempts do not advance it.
- The last search hypothesis, the final 400 characters of the latest completed
  experiment's Job report when available, and a suggested open question help
  the agent pick up the thread. Only worker evidence determines rankings.
  Check the full report with `job result RUN42` and inspect the candidate
  with `job simulation candidates RUN42` before drawing conclusions.

The summary streams retained attempts from SQLite in Run order, keeping a
fixed number of leads in memory. Read time grows with this Job's history.
`excluded` counts attempts outside the installed model, engine or supported
protocol digests. A new Job starts a separate history. No Workspace imports,
new permissions, extra simulations, or budget changes are involved. The
additional context uses input tokens on existing research requests.

## Adaptive gait research

Use `job simulation start --adaptive` followed by `job work RUN<n>` for one
manual trial. For a new campaign draft, use
`job simulation campaign create 7 14:00 --adaptive`. Review and start it as
above. Existing campaigns retain their approved protocol across restarts.
Let the current campaign finish before creating another one. The flag
expands the choices for one experiment per occurrence. All existing resource
limits and simulation-only restrictions still apply.

| Strategy | Inputs to simulate_gait | What the worker measures |
| --- | --- | --- |
| explore | 1–12 candidates or 0 for replay | Original global search or reference replay |
| refine | baseline or one earlier candidate, 1–4 neighbours | Search within ±5% of each parameter's full range, clipping intervals and wrapping phase |
| validate | one earlier candidate, zero candidates and seed 0 | Compare with baseline and idle at friction 0.70, 0.95 and 1.20 |
| compare | two distinct earlier candidates, zero candidates and seed 0 | Check both against the same references on the same three surfaces |

For example, after inspecting `job simulation candidates RUN42`, Mira can
select `RUN42/candidate_3` as `source`. Only compare uses a second selector
in `challenger`. Unused selectors are `-`. The runtime resolves parameters
from completed, compatible searches in this Job's ledger. Both training
trials must be upright. Neither a Workspace edit nor a model-supplied
parameter vector can nominate a gait. Equivalent inputs, including swapped
comparisons, require explicit replication intent after a completed experiment.

Refinement ranks the parent, neighbours and references by their worst upright
training score at 0.80 and 1.10. It evaluates the winner, parent and references
at 0.95, reusing identical roles. Check `child_beats_parent` separately from
`improved`, which compares the selected gait to the nominal references.
Validation and comparison rank by the worst of the three check scores,
excluding falls. Read `check_scores` in `check_friction` order (null means a
fall). An adaptive campaign reaches its target only when the same upright
validation or comparison winner achieves at least a 50% nominal score gain
and beats both references on every check. These fixed tests can reveal a
tradeoff, but repeated use limits their value as independent evidence.
No result changes the saved gait or controls hardware.

## Give Mira a turn

Start the normal agentic console with the updated checkout and dependency.
The console uses configured cognition and normal provider charges apply.

```text
job simulation start
```

This creates or reuses **Tend to my motor skills** and starts an occurrence.
It leaves existing definitions untouched and refuses a conflicting definition.
The command prints the exact Job and Run IDs. Use those IDs in place of the
examples below. Wait for work to return before inspecting the results.

```text
job work RUN42
job simulation history JOB7 RUN42
job file JOB7 simulation/RUN42.json
job result RUN42
```

The artifact is created only after a successful worker response and revalidation
of the current binding. The Job result is a separate cognition-authored assessment
available after terminalization. If the Job is still running, inspect `job current`
and use `job stop RUN42` to end it when needed. Another manual simulation requires a new
`job simulation start`. Neither ordinary Job starts nor schedules confer simulation
authority. No schedule or trigger is created. A missing artifact, failed worker or
model declining the tool is not evidence of a completed experiment.

During this occurrence the initiative tools are limited to catalogue lookup, the
Job's own candidate evidence and text Workspace reads, and at most one launched `simulate_gait` worker. The normal terminal outcome
tool remains available. Only the runtime writes the experiment JSON, using
create-only mode. Workspace files are historical records and may subsequently
be edited. This is process isolation for a trusted worker, not a security sandbox.

## Reproducibility and limits

The source is [TARSBox/Simulation at 2d08bb2](https://github.com/noog6/3D-Models/tree/2d08bb204da750a46bb770f8c71c0cec0d37fae2/Projects/Mira/TARSBox/Simulation).
The package includes the original tarsbox.xml. The worker adapts gait.py and
pad_search.py with the four saved padded_gait.json parameters. The XML digest
covers the base XML before the 2 mm leg pads are added. Keep the runtime revision
alongside the report for reproduction. This is the two-hinge model with provisional
actuator and contact assumptions. The sliding-leg V2 study is separate.

- Each trial commands 30 s at 50 Hz followed by 1 s settling, with 2 ms physics
  steps and early termination for a tilt beyond 45 degrees.
- In the original exploration strategy, zero candidates replay the saved gait and idle. Otherwise compare both with
  1–12 seeded random oscillators on pad friction 0.80 and 1.10. Exclude falls
  and maximize the worse forward distance minus absolute lateral drift.
- Evaluate the selected parameters at 0.95. Improvement requires a new candidate
  beating both references there without falling. This single nominal comparison
  cannot establish physical performance or generalization. The four parameters
  are amplitude (rad), frequency (Hz), relative phase (rad) and common bias (rad).
- Only one worker runs per runtime. Standalone processes are independent.
  Workers use lower priority and single-thread BLAS settings. Cancellation,
  timeout and resource cutoffs kill and reap the child.

## Daily research budget

Run `job simulation budget` before starting a simulation Job and after
`job work RUN<n>`. The command is local and requires no model request. The
same daily view appears in the simulation Job context and in capability
details for `simulate_gait`. Only the operator can change settings.
The shipped `config/mira-*.toml` profiles already include these settings.
For other deployments, add the following lines inside the existing
`[jobs]` table of the TOML file used by your service or foreground process.

```toml
simulation_daily_usd = "0.25"
simulation_daily_cpu_s = 600
simulation_daily_wall_s = 600
```

Restart with that file and check `job simulation budget`. The example sets
`cognition_threshold_usd` to `"0.250000"`. The time settings are optional.
A restart or changed threshold preserves usage already recorded in the same
Jobs database for the day.

| TOML key under jobs | Environment override | Default |
| --- | --- | --- |
| `simulation_daily_cpu_s` | `EMBODIED_SIMULATION_DAILY_CPU_S` | 600 worker CPU seconds |
| `simulation_daily_wall_s` | `EMBODIED_SIMULATION_DAILY_WALL_S` | 600 worker wall seconds |
| `simulation_daily_usd` | `EMBODIED_SIMULATION_DAILY_USD` | Unset, measure only |

Each variable in the runtime process environment takes precedence over the
corresponding TOML key. Remove a temporary override from the launching shell
or service environment to use the file setting again. A shell export applies
only to processes that inherit it. Invalid TOML settings fail configuration
loading. Invalid overrides prevent simulation admission.

Time limits are integers from 0 to 86400. Use a nonnegative TOML number or
a quoted decimal string for USD. Quoting preserves exact decimal precision.
Zero in any of these settings blocks new research episodes. Omit the USD key
and leave its override unset to track costs without a spending threshold.

### What gets charged

The Jobs database tracks one pool across authorized simulation Jobs. It starts
empty on upgrade. The date is local to the runtime's configured time zone.
A new date starts fresh without rollover. Keep that zone consistent across
processes. Each episode or worker is charged to the day it starts, even if it
finishes after midnight. Standalone CLI simulations and other databases are
outside this pool.

- Time is reserved transactionally before launch, capped by both deployment
  limits and whole seconds remaining. A small remainder may cause an early
  timeout. Under one second in either pool blocks a new episode. A successful
  worker releases unused reservations based on reported CPU and wall seconds,
  rounded up to milliseconds. Startup and cleanup can slightly overshoot.
  Simulated time and provider latency are excluded.
- Pre-launch resource refusals release the worker reservation. A running
  failure or cancellation charges elapsed time and retains the full CPU
  reservation if CPU use is unknown. A crash can leave both reservations
  charged. Check usage.cpu_ms, wall_ms and open_workers. An outstanding
  reservation does not establish that a process is still running.
- The USD threshold is checked before new research work. **An admitted
  episode can exceed it.** It is not an account-wide spending cap. Only
  cognition calls during authorized simulation work count. Separate operator
  questions, startup, vision, benchmarks and other Jobs are excluded.
  Provider charges take precedence over catalog estimates. The usage object
  separates reported_usd and estimated_usd. See [cost accounting](openrouter-cost-accounting.md).
  If cost_complete is false, known_usd is a subtotal. With a threshold set,
  an unknown price, missing meter or unsettled episode blocks subsequent work
  until settlement or a new day. Costs are recorded even when no worker ran.

Battery attention or a fresh reading at or below the configured attention
threshold blocks grants, work and launch. A failed advertised battery read
also blocks work. Hosts without voltage sensing can still run. This guard
does not continuously monitor voltage during a worker. If an already granted
Run is blocked before cognition, retry it after recovery or stop it explicitly.
A budget refusal at the worker step ends the occurrence without automatic retry.

## Deployment budgets

Set these optional environment variables on the process launching the CLI or
service. Use positive integers. Leave them unset for the pilot defaults.
The agent cannot change these budgets through tool arguments.

| Variable | Default | Meaning |
| --- | ---: | --- |
| EMBODIED_SIMULATION_START_MIB | 128 | Minimum system MemAvailable before launch |
| EMBODIED_SIMULATION_RESERVE_MIB | 72 | Minimum MemAvailable during execution, at most the start threshold |
| EMBODIED_SIMULATION_ADDRESS_MIB | 192 | Child address-space limit, distinct from resident memory |
| EMBODIED_SIMULATION_CPU_S | 60 | Child CPU limit in seconds |
| EMBODIED_SIMULATION_WALL_S | 90 | Supervisor timeout in seconds |
| EMBODIED_SIMULATION_THERMAL_C | 75 | Stop at or above this zone 0 temperature, maximum setting 100 |

For example, 142 MiB available permits launch. If memory then drops to 89 MiB
the worker can continue. A reading below 72 MiB stops it. Missing MemAvailable
blocks execution. Missing temperature or swap data is unknown. The daily battery admission check applies only to Jobs. The 50 ms sampling interval can miss brief peaks.

## Refusal and recovery

The standalone CLI reports refusals as JSON on stderr with a nonzero exit.
During Job work see `[SIMULATION]` in the runtime log. Read `phase`, `error`,
the applied limits and, for Jobs, `retryable` and `admission_refusals`. There is
no successful experiment artifact on refusal.

- `admission` means the worker never started. The first two refusals retain the
  grant. With automatic continuation enabled, the Job becomes eligible for
  another decision after 30 seconds, subject to the heartbeat, work slots and
  existing automatic step budget. Cognition may choose new parameters. With
  automatic continuation off, use `job work RUN<n>` on the same active run.
  The third refusal fails the run.
- `launch` or `running` errors fail the run without another worker attempt.
  The runtime determines these resource outcomes directly. It never parks a
  refusal waiting for a platform memory-pressure event with different thresholds.
- If upgrading with an old parked run, check `job current` and `job runs JOB<n>`.
  Stop that exact occurrence if still active before restarting. Use
  `job simulation start` after updating. The existing Job definition can be reused.

Reports and resource refusals include `available_before_kib`,
`available_min_kib` during execution and `available_after_kib` after cleanup,
plus system swap used before, peak, after and signed delta in KiB. Other processes
also affect these values. `peak_rss_kib` uses the worker's Linux VmHWM after
exec, including a final worker reading on success. It measures resident memory
including shared pages. Earlier reports used ru_maxrss, which could retain a
larger parent peak. Missing measurements are unknown.

## Offline objective replay (MIRA-055)

Use a retained single-controller validation export from a trusted source.
This command reads local JSON and prints evidence and decisions to stdout.
It has no connection to the running service, Job database, provider or worker.
It cannot start a campaign, change a target, or promote a controller.

```sh
python -m embodied_runtime.simulation.replay validation.json --reference validation.json
python -m embodied_runtime.simulation.replay later.json --reference validation.json --objective criteria.json
```

The first invocation intentionally uses the same result as its distance reference.
It answers whether the original winner already satisfied the proposed constraints.
To measure progress, pin the original validation as the reference and supply a
later validation as the first argument. Without a reference, retention is unknown.

The default report contains two assessments of the same validation.

- **gain** requires nominal score at least 1.5 times a positive baseline score.
- **directional** requires at least 80% of reference forward travel at nominal
  friction, with absolute lateral displacement strictly below 10% of the
  evaluated controller's own forward travel.

Both require independent validation. The parent must be selected and upright,
with no recorded falls and positive improvement confirmed by the worker.
Parent scores must strictly exceed both saved and idle scores at each of 0.70,
0.95 and 1.20. The adapter rechecks the three series even when the retained
summary says the target was met. Each report separates numerical comparisons
from validation. Read the outer status for the combined decision.

### Input and provenance

Use the operator archive shape. Include these fields in one JSON object.

- `simulation_only` (true), `agent` (profile identifier), `job` (positive integer),
  `protocol` (installed adaptive protocol), `source` (earlier RUNn/candidate_n)
  and `parameters` (the source's four named controller parameters).
- `validation_attempt` is the single history entry from
  `job simulation history JOB<n> RUN<n>` with run_id, plan and outcome.
  Only strategy `validate` is supported. The source, vector digest, engine,
  model and protocol must agree. A search summary or a campaign report alone
  cannot supply this evidence. No prose is interpreted as a measurement.

The reference must be a successful validation from the same agent and Job,
with a compatible protocol and no later Run ID. Reusing the same Run ID requires
identical input. Consistency checks cannot authenticate a file or reconstruct
training history. Use original exports, and keep them outside the repository.

### Version 1 criteria

For example, save the following as `criteria.json` to test a 0.35 m floor and
a separate drift constraint. This example uses an absolute floor in place of
reference retention.

```json
{
  "version": 1,
  "all": [
    {"metric": "forward", "unit": "m", "op": "ge", "threshold": 0.35},
    {"metric": "abs_lateral", "divide_by": "forward", "unit": "ratio", "op": "lt", "threshold": 0.1}
  ]
}
```

Use 1–16 comparisons. The adapter supplies nominal `forward`, `abs_lateral`,
`score`, `baseline_score` and `reference_forward` in metres. The only optional
field is `divide_by`, which requires like units and yields a dimensionless
`ratio`. Operators are `lt`, `le`, `gt` and `ge`. Thresholds must be finite
numbers. Comparisons use the decimal representation of parsed numbers.
No expressions, executable callbacks or arbitrary metric paths are accepted.

A failed requirement wins over uncertainty. Otherwise an absent measurement,
nonpositive divisor or refused attempt leaves the result unknown. Every requirement
must pass for success. A valid assessment exits zero even on fail or unknown.
Malformed criteria and incompatible records exit with a usage error.
Run `python -m unittest tests.test_objective_replay` for synthetic examples.

## Offline successor review (MIRA-056)

Reassess a validation export using the [offline replay](#offline-objective-replay-mira-055)
input format. Use a trusted local copy. The tool writes JSON to stdout. With
`--reviews` it also retains the decision in an operator-selected directory.
It reads no live Job data and makes no model calls. It cannot approve, schedule,
launch, notify, spend, promote a controller or change the original result.

```sh
python -m embodied_runtime.simulation.reassess validation.json
python -m embodied_runtime.simulation.reassess validation.json --reviews ./reviews
python -m embodied_runtime.simulation.reassess validation.json --review intent.json
```

With no authored review the offline example evaluates the original gain and
validation. A failure abandons this candidate for follow-up. Inconclusive evidence
such as admission refusal escalates for inspection and retains the recorded
reason. For a validated gain the example evaluates the directional criteria
against the same archive. A pass concludes the investigation. Excessive drift
produces a proposal for one local refinement and one separate validation.
These deterministic example decisions carry the origin `offline_example`.
They are not decisions made by a running agent. Escalation is a record only.

### Authored decisions

Supply a JSON object with `decision` and a printable `rationale` of 1–500
characters. The decisions `conclude`, `escalate` and `abandon` stop at a
review note. They cannot change the measured verdict. Only `propose` requires
both a version 1 objective and a resource request. Example intent for a
validated controller with high drift follows.

```json
{
  "decision": "propose",
  "rationale": "Test whether local refinement reduces drift while retaining forward travel.",
  "objective": {
    "version": 1,
    "all": [
      {"metric": "forward", "divide_by": "reference_forward", "unit": "ratio", "op": "ge", "threshold": 0.8},
      {"metric": "abs_lateral", "divide_by": "forward", "unit": "ratio", "op": "lt", "threshold": 0.1}
    ]
  },
  "request": {
    "experiments": 2, "candidates": 4, "cpu_s": 120,
    "wall_s": 180, "cognition_micro_usd": 250000
  }
}
```

The example request gives the prototype ceilings. Use positive integers and
exactly two experiments. Candidates apply to the first experiment. CPU seconds,
wall seconds and cognition cost (250000 micro-USD equals USD 0.25) are totals
requested for the pair. They reserve no capacity. A proposed objective must
have a measured failure, no unknown clauses and candidate metrics on the left.
The reviewer still needs to assess usefulness and feasibility.

The adapter pins the original validated source, protocol, reference Run,
three-surface upright checks against saved gait and idle, and stop conditions.
Stop on operator intervention, admission refusal, resource limit, absence of an
eligible child or completion of validation. Unknown fields, including attempts
to supply grants, routing, schedules or alternate evidence, are rejected.

### Retention and scope

Use a single private reviews directory per installation on a local filesystem
supporting hard links. Each filename is the digest of agent, Job and Run.
The record includes the original experiment key, an outcome digest, replay
checks, decision and any proposal. Keep the original export for reproduction.
Publication links a complete staged file without overwriting a prior review.
Repeats reuse identical content, including after a restart. Different evidence
or decisions for that same identity produce a conflict. Preview alternatives
without `--reviews`. Separate directories do not share deduplication.

Records are unauthenticated review material. An operator must still verify
the source and any future grant independently. Nothing consumes these files
as instructions. No runtime configuration, live integration or migration is
needed. Run `python -m unittest tests.test_reassessment tests.test_objective_replay`
for synthetic examples.

## One delegated successor (MIRA-057)

A local operator can give the existing motor Job one opportunity to follow
a completed adaptive win with a bounded simulation investigation. There is
no profile toggle. Installing the code grants nothing. The ordinary campaign
still stops at its original target. The Job cannot renew this grant.

### Inspect before delegating

Substitute the current Job ID and its terminal validation Run. These reads
do not grant work.

```text
job simulation campaign status
job simulation budget
job simulation campaign preview JOB6 RUN26
```

Preview requires a current adaptive campaign in `target_met`, its last
validation Run completed, the original upright source in the same Job ledger,
a verified gain, and an unmet directional objective. The runtime rebuilds
the MIRA-056 example from local history. Neither an offline file nor a model
response can grant authority. Check the profile, reference distances, candidate,
requested resources, configured limits and duration. The preview ID binds the
scope and evidence to the parent campaign and Job definition. It is a freshness
check. Operator access to the local console controls permission.

Only when ready to allow paid work, substitute the returned preview ID in
`job simulation campaign delegate JOB6 RUN26 <preview-id>`. The six-hour
window starts at delegation, including any time spent offline or busy.
Check the nested `successor` field in campaign status or report. The outer
state and target Runs continue to describe the original investigation.
Inspect the individual results with `job result RUN<n>` and
`job simulation history JOB6 RUN<n>`.

Use `job simulation campaign revoke JOB6 RUN26` or campaign `stop` to
cancel outstanding authority and request cancellation of active work. This
cannot recall a submitted provider call or erase costs. No pause, extension,
second delegation or recursive follow-up is available. Replacement requires
the successor to be terminal. Save the report before replacing the campaign.

### Scope and outcomes

- The existing coordinator offers a paid Job episode at the next eligible
  poll. The agent can decline or initiate a fresh local refinement of the
  pinned source with up to four candidates. No new Job or schedule is created.
- After at least one hour from the first episode's end, the agent may choose
  one upright child of that exact refinement for a separate validation, or
  decline. The original Job's prohibition on scheduling still applies. The
  runtime owns this second opportunity under the same grant.
- Validation requires at least 80% of the parent's nominal forward distance,
  absolute lateral drift strictly below 10% of the child's forward distance,
  and upright wins against saved gait and idle at 0.70, 0.95 and 1.20.
  Read the successor verdict and checks independently of the original win.
- No valid experiment, admission refusal, missing eligible child, expiry,
  changed scope or exhausted budget ends the opportunity. Busy attention or
  capacity defers admission within the window. The coordinator persists each
  claim before granting work. After restart a waiting validation can proceed.
  An interrupted in-flight claim cannot be replayed. A crash can leave a
  claimed stage visible until revocation or expiry.
- Per-worker limits must fit within 60 CPU and 90 wall seconds each. The
  shared daily limits, overall allowance, power, memory and thermal controls
  still apply. Each episode ends by local midnight or grant expiry. The
  second episode may occur the following day within the same six hours.
- The cognition admission threshold is the lower of USD 0.25 and the
  configured daily threshold. Conservatively count shared simulation costs
  on both the issue day and the current day, including prior work. Recheck
  before worker dispatch with known in-flight charges. Incomplete settled
  accounting blocks further admission. An admitted episode can exceed the
  threshold. No extra funds are reserved.
- No controller promotion, hardware action, delivery or changes to unrelated
  responsibilities are authorized.
