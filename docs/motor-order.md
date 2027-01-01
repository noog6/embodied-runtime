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
