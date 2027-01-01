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
