# Mira's first local motor experiment

This Linux pilot runs one fixed headless TARSBox experiment. The operator provisions
the dependency and starts a run. The agent can inspect its prior reports, choose a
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

Replay ignores the seed and runs two nominal rollouts at friction 0.95.
Search uses the seed solely to draw new oscillator parameters. All controllers
including the baseline and idle use both fixed training values, 0.80 and 1.10.
A four-candidate search therefore runs 15 rollouts including the two nominal
references and the final winner evaluation. `training_falls` counts controllers
disqualified for falling on at least one training surface. It cannot identify
the number of individual falls. The current interface has no friction override.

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
job file JOB7 simulation/RUN42.json
job result RUN42
```

The artifact is created only after a successful worker response and revalidation
of the current binding. The Job result is a separate cognition-authored assessment
available after terminalization. If the Job is still running, inspect `job current`
and use `job stop RUN42` to end it when needed. Another simulation requires a new
`job simulation start`. Neither ordinary Job starts nor schedules confer simulation
authority. No schedule or trigger is created. A missing artifact, failed worker or
model declining the tool is not evidence of a completed experiment.

During this occurrence the initiative tools are limited to catalogue lookup, the
Job's own text Workspace reads and at most one launched `simulate_gait` worker. The normal terminal outcome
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
- Zero candidates replays the saved gait and idle. Otherwise compare both with
  1–12 seeded random oscillators on pad friction 0.80 and 1.10. Exclude falls
  and maximize the worse forward distance minus absolute lateral drift.
- Evaluate the selected parameters at 0.95. Improvement requires a new candidate
  beating both references there without falling. This single nominal comparison
  cannot establish physical performance or generalization. The four parameters
  are amplitude (rad), frequency (Hz), relative phase (rad) and common bias (rad).
- Only one worker runs per runtime. Standalone processes are independent.
  Workers use lower priority and single-thread BLAS settings. Cancellation,
  timeout and resource cutoffs kill and reap the child.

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
blocks execution. Missing temperature or swap data is unknown. No battery budget
is enforced. The 50 ms sampling interval can miss brief peaks.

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
