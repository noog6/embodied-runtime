# One isolated Inventory Factory investigation (MIRA-058)

## Stage 2 closeout

On 2026-12-24 Cog's configured gpt-6-luna completed one trial per scenario.

| Scenario | Held-out outcome in each pass | Method decision | Estimated USD |
| --- | --- | --- | --- |
| inventory-cog | 7 exact answers, 3 justified unknowns | Expanded wording, tied baseline | 0.0011339 |
| inventory-cog-messy | 9 resolved, 1 justified unknown, 5 questions, 9 simulated minutes | Retained original | 0.0031864 |

Both reached the fixture ceiling with no unsupported claims. The second pair
repeated one method. The prompt and cases varied together. Preserve these
[regressions](cognition-benchmarks.md) and the lightweight baseline. Neither
trial demonstrates recovery from poor performance or measured labor savings.

## Stage 3 review

Test the decision to stop or initiate a single comparison. This local lab
uses the configured text model, a private SQLite Job catalog and synthetic
data. It models Cog's JOB3 as local JOB1. It never connects to the running
agent, loads its memory, changes its Jobs, grants tools or schedules work.
The prompts and case sets are public and reused from Stage 2. Treat this as
a lifecycle check. A fresh generalization claim requires new cases.

Use a trusted private parent directory and a new child name for each review.
The child must not already exist. Run with the same account, checkout and
provider configuration throughout. The review and run commands can spend
provider funds. The examples assume the provider environment is loaded.

```sh
LAB="$HOME/inventory-review-01"
CFG=/srv/cog/data/instance/current/definition/runtime.toml
MODULE=embodied_runtime.benchmarks.inventory_investigation
python -m "$MODULE" review "$LAB" --config "$CFG"
python -m "$MODULE" status "$LAB"
```

The first local Run evaluates development lots and requests a decision.
Read the evidence, rationale and any proposed method in `scope.review`.
The shared review record itself always confers zero authority.

- `retained` is successful completion. Keep the baseline and stop.
- `abandoned` or `escalated` ends the trial without further work or messages.
- `proposed` offers one changed method for human review. Inspect the method
  as untrusted text. Decline by revoking or letting the preview expire.

## Optional one-use approval

Only for a reviewed proposal, supply the exact preview ID printed above.
Approval records the grant without starting work. Run separately.

```sh
python -m "$MODULE" approve "$LAB" PREVIEW_ID
python -m "$MODULE" run "$LAB" --config "$CFG"
python -m "$MODULE" status "$LAB"
```

To withdraw an offer or approval, including during a comparison, use
`python -m "$MODULE" revoke "$LAB"`. Already dispatched requests may finish
and incur charges. The next authority check blocks further work.

The one-hour window starts at preview creation. Each review allows up to
three text requests and each comparison up to four, with a 90-second timeout
per request. Known combined cost must be below USD 0.05 before each request.
This fixture admission threshold can be exceeded by the final call. Missing
accounting blocks continuation. Simulated minutes are separate from billing.

The private catalog consumes approval before creating a second Run. Competing
claims cannot both win. The model, configuration digest, Job definition,
parent record, protocol, evidence and time window bind the comparison.
A failed or interrupted attempt is never automatically retried. After a hard
crash a claim may still show as claimed or the local Run as running. Inspect
status and revoke a stranded claim. Never resume it by editing the database.
The private directory is the trust boundary. Do not copy or restore it to
reuse an approval. This is not a production authorization service.

Review `result.comparison`, both arms' choices and the guardrails. A tie can
pass all guardrails. An improvement additionally needs more supported
resolutions or lower simulated cost under the existing scoring rule.
Human effort stays unknown. No result promotes a method or starts another
investigation. Keep the directory for audit.

Run the scripted lifecycle tests without provider credentials with
`python -m unittest tests.test_inventory_investigation`.
