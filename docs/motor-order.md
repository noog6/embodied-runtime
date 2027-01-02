# Cog motor order commissioning

Use the paired [ReFactory runbook](https://github.com/noog6/ReFactory/blob/main/factories/motor_skill/orders/PO-0002/commissioning.md)
after both releases are installed. The runtime needs no simulator dependencies,
Git access or general command capability. Manual console work is the only
entry. No dialogue tool, scheduled dispatch, hardware, training or JOB6 change.

1. Create a fresh enabled Job named exactly **Reproduce Mira Gen 2 PO-0002**
   with target agent:cog, no schedule, assignment, simulation authorization
   or procedure experiment. This name selects a restricted path even when
   the grant is missing. Do not reuse another responsibility.
2. Start a manual occurrence. Note the Job ID, Run ID and task UUID before
   issuing work. Provision the root-owned grant and one-request service per
   the runbook. Verify the reviewed broker digest matches BROKER.
3. Issue one manual work step for that run. Cog sees the fixed order and
   can decline. The adapter authenticates the worker, sends only the grant
   digest, and checks the live binding while waiting. The worker owns
   the unique launch reservation. No recovery path launches a second attempt.
4. Compare the Job result's machine facts and Cog's assessment with the
   private worker receipt. The worker retains full artifacts. Review and
   incomplete outcomes fail the Job. A rounding-only evaluation preserves
   the byte-level review status. A model decline or lost response can leave
   a failed Job despite completed worker evidence.
5. For lost acknowledgement, reconcile the worker first. A later manual
   occurrence of the same Job with its own inspect grant reads the original
   owner's result as historical evidence. Never infer a fresh launch or a
   physical capability. Remove the grant and stop the worker after use.

Run `python -m unittest tests.test_motor_order tests.test_software_replay`
in the development environment. Confirm missing authorization fails closed
on the deployment host before commissioning the one real submission.

## Recover the RUN62 assessment on cog-serve

The worker completed PO-0002. The earlier generic assessment fallback
cannot establish why reporting failed. Reports now allow 4,000 characters.
Only invalid formatting or content validation receives one additional
tool-free generation from the same verified evidence. Each call has a
60-second timeout. The invalid response is discarded. A timeout, backend
exception or valid decline ends reporting immediately. A failed report
still fails the Job. The first report line preserves the original worker
assessment and records a separate reporting outcome and validation errors.

The [commissioning helper](../scripts/commission_run62.py) is specific to
JOB15, the original RUN62 task and the two installed services. Use the
checkout owner in SSH. Review the merged diff before running the helper.
Use the merge revision containing just this change if main has moved.

```bash
cd /srv/cog/repos/embodied-runtime
git fetch origin
REV=$(git rev-parse origin/main)
git diff --stat 8610fb3 "$REV"
HELPER=$(mktemp "$HOME/refactory-commissioning/run62-XXXXXX")
git show "$REV:scripts/commission_run62.py" > "$HELPER" &&
  python3 -I "$HELPER" deploy "$REV"
```

Deploy expects main at 8610fb3 and ignores untracked packaging artifacts.
It stages both wheels and runs the focused tests before requesting a
maintenance window. In the Cog console use jobs and job current to confirm
no live work before typing DEPLOY in SSH. On upgrade failure the helper
attempts rollback using the retained previous wheel and original commit.
If rollback fails, check the checkout and service before doing anything else.

Reconnect to Cog after restart. Run job start JOB15 once. Keep that console
open. In the same SSH shell run `python3 -I "$HELPER" inspect`. Paste the
entire Started JOB15 line. The helper checks the owner, receipt, installed
broker and both imports. It archives the original grant if still present.
A different active grant blocks commissioning. Only an inspect grant can
be issued. The operator must supply the exact live task and the runtime
checks it again. Within 15 minutes issue the printed job work command in
Cog and read the printed job result command after completion.

Once the report is persisted and the worker is inactive, use
`python3 -I "$HELPER" finish` to archive the inspection grant. Do not retire
a grant during report generation even if the worker has already exited.
On setup failure check systemctl status motor-order.service and the grant
before proceeding. Never delete the claim or rerun the simulation to
recover an assessment. The original failed JobRun stays in history.

## PO-0003 on cog-serve

For upgrades from #312 use [PO-0004](#po-0004). The historical deployment block below targets #312 only.

Requires the commissioned PO-0002 release, ReFactory and runtime PRs merged,
and the operator account with existing sudo and Git access. Start on main at
ca52939. Close the interactive Cog console with quit so the helper can attach.
Use one SSH session. The bootstrap expects only this release after #311.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0003-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "c81d1b7c8bd0bc58c2337ff25ea7ba079609b6292f1ac6f7747829396af853f4  $helper" | sha256sum -c -
  python3 -I "$helper" deploy "$release"
)
```

The helper validates the scoped diff and #311 helper, builds both wheels,
tests the staged release, fetches the pinned worker files and verifies two
nominal trials under the worker account. ReFactory's active checkout stays
unchanged. Review the jobs list before typing DEPLOY. A second idle check
precedes the service stop. On failed upgrade it attempts to restore the prior
wheel and checkout. If rollback fails reconcile before restarting Cog.
The new static worker stays dormant until an operator request.

After the ready message, authorize one bounded sweep and wait for the report.

```bash
python3 -I /srv/cog/repos/embodied-runtime/scripts/po0003.py run
```

This uses the existing local console to find or create the named agent:cog
Job, start one occurrence, bind an expiring grant, verify the socket as Cog,
issue targeted work once, print the retained Job result and retire the grant.
Cog may decline. Allow 30 minutes of simulation plus reporting. Stay
connected. The printed elapsed times include unattended work. Time operator
attention separately from the first paste to the final report. Record any
extra interactions, retries or manual evidence retrieval against the goal of
two Bash blocks and at most 15 minutes of operator time.

### Repeat and recovery

Use the second command with `run refine` for the supplied fine grid, or
`run /absolute/path/plan.json` for a bounded alternative. No deployment
is involved. See the [default plan](https://github.com/noog6/ReFactory/blob/main/factories/motor_skill/orders/PO-0003/order.json).
Keep exactly the five increasing numeric arrays. Load starts at zero and
includes a positive point through 8 N (65 levels maximum), pack 6.4–8.4 V
(5), guide 0–1.3 N (5), play 0–4 degrees (6), cap 70–110 percent (5).
Limits include 4,000 combinations and the 4 KiB grant. Each new submission
is an explicitly authorized new experiment, even with identical parameters.

For a completed worker batch with missing commentary, replace run with
`inspect 64` using the actual numeric source Run. The worker compares the
retained claim and CSV digest. The new assessment reports historical evidence.
The runtime retains the summary and report in the Job result, with the CSV
digest, owner and plan digest. Detailed tables remain worker-private.

On a disconnect or unexpected console reply, check jobs, job current and
job result for the printed Run. Do not automatically submit a replacement.
Check motor-envelope.service and /var/lib/refactory-envelope/RUNn before
clearing any stale authorization. If work is terminal, stop that unit and
retire only its matching /run/refactory-envelope/grant.json. Leave claims
and prior receipts intact. A missing receipt or incomplete table cannot
establish a successful batch. This path does not enable training or hardware.

## PO-0004

From #313 use [PO-0005](#po-0005). The following installation block is historical.

Merge [ReFactory #48](https://github.com/noog6/ReFactory/pull/48) first,
then the companion runtime change. This upgrade expects cog-serve at
a11e3e5 (#312), the installed PO-0002 twin and environment and inactive
workers. The deployed PO-0003 order remains available. Its original
installation instructions above apply only to that earlier release.

### Two operator commands

Exit any attached Cog console with `quit`. Leave the service running.
Use the checkout owner in Bash. Keep SSH connected and enter credentials
locally. The shared script retains its original filename. Select PO-0004
explicitly for both operations.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0004-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "371f46154e0c9919533c987693a0cc6bb900ea782663224054012addd04532c7  $helper" | sha256sum -c -
  python3 -I "$helper" --order PO-0004 deploy "$release"
)
```

Check idle status and type DEPLOY when prompted. The helper checks the
console before builds, retains old and new wheels, checks changed paths
and worker pins, runs regression and neutral weight checks, stages the
static unit and verifies both imports across the restart. Rollback covers
the runtime checkout and package. The separate static unit and worker
files may remain staged on failure. Proceed only after the ready message.

```bash
python3 -I /srv/cog/repos/embodied-runtime/scripts/po0003.py --order PO-0004 run
```

The second command creates or reuses **Mira Gen 2 balance PO-0004**,
starts a manual JobRun, authorizes that task once, requests work and
prints its result. Cog can decline before submission. Terminal results
retire the grant. Measure active operator time separately from elapsed
machine time. The target is two pastes and ≤15 minutes of attention.
Simulation has a 30 minute timeout plus reporting. No further prompts
are planned during computation.

### Evidence and recovery

[Protocol and criteria](https://github.com/noog6/ReFactory/blob/main/factories/motor_skill/orders/PO-0004/README.md)
cover the free torso, separate pad loads, steady hold, single support,
recovery and 5.9 V faults. The runtime validates grid order, finite values,
flags and selected invariants against rounded CSV values. The worker
computes flags from full precision time series. Raw trajectories are
not retained. Source identity, plan and CSV digests, counts and assessment
are in the Job result. Treat grid outcomes as model evidence only.

Use the same order selector with `run refine` for the optional paired
time steps or `run /absolute/plan.json` for bounded data changes.
`inspect N` reads the completed source Run N without re-execution.
On lost confirmation check jobs, job current and job result for the printed
Run. Reconcile motor-balance.service and /var/lib/refactory-balance/RUNn.
Stop the worker and retire only the corresponding /run/refactory-balance/grant.json
after verifying terminal status. Never delete a spent claim or blindly
resubmit. No new scheduler, ordinary dialogue tools, training or hardware.

## PO-0005

For the upgrade from #314 use [PO-0006](#po-0006). The deployment block below is historical.

Merge the [ReFactory order](https://github.com/noog6/ReFactory/tree/main/factories/motor_skill/orders/PO-0005)
first, then the companion runtime change. Upgrade from #313 (7268726),
with PO-0002 inputs installed and existing workers idle. Close any
attached Cog console with `quit`. Leave the service running. Use Bash on
cog-serve as the checkout owner. Keep SSH connected.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0005-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "c32cf1a77ff88f56615cb94494edc56764ae23089a1f8741f35aebb754666aae  $helper" | sha256sum -c -
  python3 -I "$helper" --order PO-0005 deploy "$release"
)
```

Confirm DEPLOY when idle. The shared helper retains its PO-0003 filename,
stages a separate static unit and release, verifies pinned inputs, runs
regressions and keeps a runtime rollback wheel. The unit may remain
staged on failure. Wait for the PO-0005 ready message before proceeding.

```bash
python3 -I /srv/cog/repos/embodied-runtime/scripts/po0003.py --order PO-0005 run
```

The helper creates or reuses **Mira Gen 2 dynamic locomotion PO-0005**,
binds one grant to the manual JobRun and prints the result. Cog may
decline. Terminal confirmation retires the grant. Allow 30 minutes for
simulation plus reporting. Measure active attention separately. The goal
is at most 15 minutes across the two pastes.

The default study compares Penguin, Tripod, Shuffle and Rocker over 144
cases. Rank candidates only after excluding falls, strikes, cutoff,
unsettled endings and travel or linkage violations. Check the paired
250 and 500 µs outcomes and lead side before recommending follow-up.
The worker retains 5 ms traces and a CSV under /var/lib/refactory-dynamics/RUNn.
A result includes source, plan and CSV hashes and strategy summaries.
Rendering is offline. See the order README for the trace format.
No new hardware, training, scheduling or ordinary conversation tools.

For an optional voltage grid replace run with `run refine`. Custom
`run /absolute/plan.json` uses bounded subsets of the order axes. For
existing complete evidence use `inspect N` with its source Run number.
On a lost reply check jobs, job current and job result before acting.
Reconcile motor-dynamics.service, its retained claim and the matching
/run/refactory-dynamics/grant.json. Stop and retire only the matching
grant after confirming terminal status. Preserve claims and avoid automatic retries.

## PO-0006

Merge the [ReFactory worker](https://github.com/noog6/ReFactory/tree/main/factories/motor_skill/orders/PO-0006)
then this runtime release. Start from clean tracked main at #314 (8e14c30) or #315 (4761365),
with PO-0002 installed and all workers idle. Close the interactive console
with `quit`. Use Bash on cog-serve as checkout owner. Allow a long idle window.
The helper checks both repositories, builds a rollback wheel, stages a static
worker and a root-owned supervisor and tests before asking for DEPLOY.
A failed runtime upgrade attempts checkout and wheel rollback. The idle
worker files may remain staged. Keep SSH connected during installation.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0006-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "6c0ac79bae3cb11b40771efed6541c12b4cc901a14689558f1125349db550c89  $helper" | sha256sum -c -
  python3 -I "$helper" --order PO-0006 deploy "$release"
)
```

After the ready message, issue once.

```bash
python3 -I /srv/cog/repos/embodied-runtime/scripts/po0003.py --order PO-0006 run
```

This starts a manual **Mira Gen 2 gait training PO-0006** JobRun. Record
the printed RUN number. SSH may disconnect after the systemd handoff.
Keep the single Cog console free through result collection. Avoid restarting
Cog or rebooting. The elapsed launch time excludes training. The supervisor
requests work as cog. Cog may decline. Only a matching one-use grant allows
the simulation worker to run. The 12-hour compute cap has an additional
15-minute grant allowance for setup and reporting. No automatic retries.
The distinct `run refine` option is a new 352-trial pilot.

For RUNn replace n with the printed number. Check `journalctl -u po0006-runn`
using lowercase run and the number, and the worker generation log at
`/var/lib/refactory-training/RUNn/log` with operator privileges. The supervisor
checks terminal status, stops the worker and retires the matching grant.
It saves console output to `~/refactory-commissioning/PO-0006-RUNn/report.txt`.
On success it exports verified traces as refactory-worker and renders
`progress.gif` and `bloopers.gif` as the checkout owner, with `replays.zip`
in the same folder. These are simplified pose projections of nominal
first-lead checks and the highest-tilt training fall per family. Raw training
rows remain worker-private. Cog evaluates only the paired checkpoint table.

If handoff, console, export or render fails, check the supervisor journal,
motor-training.service and the existing JobRun before intervening.
Do not submit again or delete claims. After confirming a terminal run and
no live supervisor, stop any remaining worker and retire only its matching
grant under /run/refactory-training. Use `inspect N` in place of `run`
with the original numeric source for a fresh report on complete evidence.
Partial simulation records cannot resume. No real robot or JOB6 access.

### PO-0006 decision accounting and startup

The #315 upgrade reuses the installed worker after checking its inputs.
A decline can leave a listener behind. Preflight can remove a lone
order.sock owned by refactory-worker with group cog and mode 0660 only
with an inactive worker and absent grant. Prior reports and claims remain.
After a decline, launch a fresh run once the cause has been addressed.

Cog receives a breakdown derived from the validated plan. The full run
shares one randomized environment per generation across candidates.
Training uses 4 families × 50 generations × 24 individuals × 2 leads
(9,600 trials). The five fixed scenarios apply only at evaluation,
with 4 families × 5 checkpoints × 5 scenarios × 2 leads × 2 timesteps
(400 trials). Both sets fit the 10,000 total. Cog retains the choice
to decline before dispatch.

The launcher checks up to 60 times for a terminal report or nonempty
trials.csv. An early report is displayed on failure. After a timeout,
check the existing run. A systemd handoff alone does not establish training.

## PO-0007

Upgrade from #316 (2c04d05) after merging the [ReFactory order](https://github.com/noog6/ReFactory/tree/main/factories/motor_skill/orders/PO-0007)
and this runtime release. Earlier deployment blocks above are historical.
Keep Cog idle, exit the interactive console and leave it free for the
supervisor. Run as the commissioning operator on cog-serve.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0007-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "5297de4c52a4895a76d752c3d99e68deeeff3fc4b816a7a3580ee51645009fe1  $helper" | sha256sum -c -
  python3 -I "$helper" --order PO-0007 deploy "$release"
  python3 -I scripts/po0003.py --order PO-0007 run
)
```

Confirm DEPLOY only while idle. The helper verifies the expected change
set and worker hashes, stages rollback and checks the installed PO-0002
rig. It opens a manual Mira Gen 2 active slides PO-0007 JobRun.
Cog can decline. The single-use motor-stroke.service has six CPUs of quota,
4 GiB and an isolated simulation environment. Allow several hours for the
12-hour training budget. Record the assigned run number n. Wait for trial
data confirmation before disconnecting. Never resubmit on an uncertain handoff.

* Check /var/lib/refactory-stroke/RUNn/log as an operator and journalctl
  -u po0007-runn.service with the numeric suffix substituted. After a
  terminal result the supervisor retires the grant and writes report.txt
  in ~/refactory-commissioning/PO-0007-RUNn/. Wait for Replays saved
  before copying progress.gif, bloopers.gif and replays.zip.
* On failure inspect the report and both unit journals first. Preserve
  claims and receipts. For a completed source with missing reporting,
  after reconciling the original grant and idle state, use
  python3 -I scripts/po0003.py --order PO-0007 inspect n
  with the original number. This is a new inspection of historical evidence.
* A separate optional run refine selects a 368-episode pilot. The default
  uses 49,600 Gorilla training episodes plus 400 paired-resolution
  evaluations, including frozen Rocker and Gorilla controls. Compare
  paired gait and useful-slide results separately. The horizon increases
  to 50 cycles. Review mechanical work, slip and contact loads as well as
  forward travel. The worker exports trials and checkpoint means alongside
  selected motion traces. This produces simulation evidence only.

## PO-0008

Merge [ReFactory PO-0008](https://github.com/noog6/ReFactory/tree/main/factories/motor_skill/orders/PO-0008)
observer release first, then the runtime. This combined upgrade includes Stage 3 and starts from #318 (a56acdf).
Use only from that baseline. Merge the matching ReFactory observer update before staging. See
[Cog supervision](jobs.md#cog-supervision) for workload tags and opt-in alerts.
No approval for stopping, retrying or restarting a campaign follows from an alert.
A Task pause cannot suspend the motor worker. Loss of the runtime connection
can terminate it. The optimizer history records means and evaluation results,
not a resumable state. On restart reconcile interrupted Runs before requesting
a separately approved attempt. Never treat telemetry as shutdown clearance.
Hold until RUN72 is terminal, exports are collected, the supervisor has
exited and all grants are retired. No new trial is part of this upgrade.
The helper checks for transient PO-0006 through PO-0008 supervisors even
after grant retirement. Verify the expected exports independently. A supervisor
can exit unsuccessfully. Staging and offline tests precede confirmation.
Only DEPLOY authorizes worker installation and runtime restart. Keep the prior
unit available for rollback. If upgrading fails, restore the prior unit
and reload systemd before commissioning another campaign.
Keep the prior sweep.py for reproducibility (its hash is unchanged).
Prior deployment instructions are historical. The checkout and installed
wheel must agree. Exit the interactive console, keep Cog idle and run on
cog-serve as the commissioning operator.

```bash
(
  set -e
  cd /srv/cog/repos/embodied-runtime
  git fetch origin
  release=$(git rev-parse origin/main)
  helper=$(mktemp "$HOME/refactory-commissioning/po0008-XXXXXX")
  git show "$release:scripts/po0003.py" > "$helper"
  echo "9afc1ff0b7cf2c23eb0841c8d4eb1eedd02cc9e02774894b81f473a402cc1cad  $helper" | sha256sum -c -
  python3 -I "$helper" --order PO-0008 deploy "$release"
)
```

Confirm DEPLOY only when idle. The helper stages rollback, checks the
worker pins and existing PO-0002 dependencies. Verify four available slots
if the separately managed Cog host setting has been applied.
Only on separate approval request a manual run with
`python3 -I scripts/po0003.py --order PO-0008 run refine` (pilot) or
omit `refine` for the full campaign. During the pilot compare live counts
with complete ledger rows and verify progress disappears after retirement. Cog can decline. Record the run
number and wait for trial data confirmation before closing SSH.
Leave the console free. The grant covers one simulation campaign
of up to 12 hours. The detached supervisor handles cleanup and export.

* For run number N read /var/lib/refactory-rocker/RUNN/log with sudo.
  If there is no operator report inspect the journals for po0008-runN.service
  and motor-rocker.service. Replace N with the numeric suffix. Do not
  resubmit after an unconfirmed handoff. Reconcile service and grant first.
* After Replays saved, collect report.txt, progress.gif, bloopers.gif
  and replays.zip from ~/refactory-commissioning/PO-0008-RUNN/.
  The ZIP includes trials, checkpoint means and selected pose traces.
  If a completed source needs a new assessment after cleanup, use
  python3 -I scripts/po0003.py --order PO-0008 inspect N to read retained
  evidence. A separate optional run refine selects a 240-episode pilot.
* The full budget has 49,200 training and 800 evaluation rows. Compare
  paired 50-cycle gait passes across checkpoints and speed thresholds.
  Compare actual and commanded hip angles and check slip, loading, work
  and timestep sensitivity. These are simulation results. The worker's
  ±180° hip range is provisional. No physical controller is installed.
