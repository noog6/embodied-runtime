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

During this occurrence the initiative tools are limited to the Job's own text
Workspace reads and one `simulate_gait` attempt. The normal terminal outcome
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
- One active worker per runtime, lower priority, single-thread BLAS settings,
  192 MiB address-space limit, 60 CPU seconds and 90 s wall time. Cancellation
  kills and reaps the child. Standalone invocations are independent.
- The supervisor checks before launch and while running. It aborts below 128 MiB
  of available system memory or at 75 °C on thermal zone 0 when readable. These
  are pilot cutoffs. Unknown telemetry cannot enforce its corresponding cutoff.
  There is no automatic battery budget or unattended training loop.
