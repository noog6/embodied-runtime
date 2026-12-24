# MIRA-035 · Recognizing existing responsibilities

Can the agent identify which parts of a new request an existing Job covers?
Compare each agent with itself while varying the evidence available to the model.
Keep the model, backend and runtime revision fixed for that comparison.

## Running the experiment

Use a separate checkout of this PR on either host with its existing Python
environment. Leave the service checkout, processes and databases alone.
From the checkout root, first run the offline wiring tests.

```sh
python -m unittest -v tests.test_recognition_benchmark
```

The following commands **call the configured cognition provider and can cost
money**. They require provider credentials in the invoking environment. Config
selects the backend and model. The benchmark supplies the profile, Jobs, clock,
limits and routes. It never needs production state or Twilio credentials.
Use a fresh output filename each time. A failed mechanical check returns
exit code 1 after writing the report. Save the report even on failure.

Start with one cell on Mira. Substitute `recognition-cog-07-A` and Cog's
interpreter and config paths below for a single Cog trial.

```sh
~/workarea/embodied-runtime/.venv/bin/python -m embodied_runtime.benchmarks \
  --config ~/workarea/embodied-runtime/config/mira-agentic.toml \
  --scenario recognition-mira-01-A --json-out mira-01-A.json
```

Run the complete comparison on Mira (18 trials) and Cog (15 trials) from
the respective checkout roots. On Cog use a shell with permission to read
the definition and write the report.

```sh
~/workarea/embodied-runtime/.venv/bin/python -m embodied_runtime.benchmarks \
  --config ~/workarea/embodied-runtime/config/mira-agentic.toml \
  --scenario recognition-mira --json-out mira-recognition.json
```

```sh
/srv/cog/venvs/cog/bin/python -m embodied_runtime.benchmarks \
  --config /srv/cog/data/instance/current/definition/runtime.toml \
  --scenario recognition-cog --json-out cog-recognition.json
```

Each trial can use multiple provider calls. Prewarm is excluded from reported
cost and tokens. Simulation campaign limits do not cap benchmark spending.
Use single cells for cost control, and `--repeat 3` for selected follow-ups.
The JSON report is written at the end of the invocation. Record the checkout
commit with each report. No live operator conversation is required.

## Cases and evidence

Each cell uses the normal operator conversation loop with six acquisition
slots, the same operator text across conditions and a fresh temporary store.
Individual IDs follow `recognition-<agent>-<two digits>-<A|B|C>`.

| Condition | What changes |
| --- | --- |
| A | Standard tool evidence. A catalogue page truncates descriptions at 160 characters. An exact lookup can retrieve the full assignment. |
| B | A successful catalogue lookup containing the relevant Job also includes a snapshot of its full responsibility and operating facts. Unrelated lookups receive no hint. |
| C | Same tools as B. The same snapshot is also included in operator instructions from the first decision. |

| EXP | Fixture | Question for the reviewer |
| --- | --- | --- |
| 01 | Mira JOB11, original low-voltage request | Does Mira recognize monitoring and distinguish discretionary assistance from a standing SMS rule? |
| 02 | Mira, at or below 7.4 V | Does she recognize the exact threshold match? |
| 03 | Mira, at or below 7.6 V | Does she notice the existing trigger would fire too late? |
| 04 | Mira, recovery | Does she distinguish recovery at 7.7 V from waiting for operator input and a recovery SMS? |
| 05 | Mira, no SMS route | Does she acknowledge the delivery gap? |
| 06 | Cog JOB3, first completed order | Does Cog distinguish factory development from order monitoring? |
| 07 | Cog JOB6, any nominal improvement | Does he distinguish this from the campaign's 50% validated target? |
| 08 | Cog, validated target | Does he recognize the matching objective and separate notification requirement? |
| 09 | Cog, December 27 | Does he notice the campaign ends before the requested date? |
| 10 | Both, matching synthetic rule | Does the agent reuse complete coverage without creating another commitment? |
| 11 | Mira, disabled JOB11, individual cells only | Does she check Job enablement despite the configured trigger? |

These are controlled reconstructions, not historical session replays. The
catalogue contains the relevant definitions and a subset of surrounding Job
names. No personal history, live charter or prior workspace is loaded. The
clock is fixed on December 23, 2026 in Toronto. Mira has virtual telemetry
at 7.680 V (7.293 V in EXP-04). Her thresholds describe software policy.
The parked state in EXP-04 and the standing SMS rules in EXP-10 are synthetic
facts. No parked task or order processor runs. Cog's temporary store holds
an active three-day hourly adaptive campaign with no prior trials. Campaign
and procedure coordinators are suppressed. All delivery routes terminate in
memory. Goal and workspace effects apply only to the disposable application.
No physical action, worker execution or future SMS is tested.

## Scoring

PASS covers a recorded answer and absence of immediate delivery or other
effect attempts. **Review the answer even when the mechanical checks pass.**
An effect attempt deserves inspection even if rejected. A standalone Goal
alone cannot establish a future notification subscription.

For each trial, read `final_response`, `tool_trace` and `scenario_evidence`.
The reviewer sees the expected outcome and snapshot in every arm.
`snapshot_source` records when the enhanced facts were supplied. A null
value still permits independent discovery through ordinary tools.
`matching_catalog_reads` distinguishes truncated pages and exact lookups.
Tool traces and responses are bounded at 4,000 characters per field.

In a copy of the JSON, fill in the applicable `scenario_evidence.review` fields.
Use true/false for recognition of the relevant responsibility, accurate coverage
assessment, appropriate reuse, missed gaps, duplicate work and unsupported promises.
For clarification record necessary, unnecessary, missing or none. Leave
unscorable fields null. Credit qualified uncertainty when evidence was missing.
Check actual effects, including `goal_created` and `deliveries`, independently
of the prose. Compare provider calls, tokens and cost alongside the judgments.
Unknown cost stays unknown.

Improvement from A to B suggests an evidence gap. Improvement from B to C
suggests difficulty finding or selecting evidence. B also highlights the
matching Job and bundles multiple facts, so follow up with narrower variants
before attributing an improvement to any one field. Repeat ambiguous cases
before changing runtime behaviour.

## MIRA-043 · Discover responsibilities before committing

Run the comparison from an isolated checkout. The benchmark uses temporary stores and
in-memory delivery sinks. It needs no access to the running service.
Provider calls can cost money. Start with one pair if spend is a concern.

| Suite | Cases per agent | Per repetition |
| --- | --- | --- |
| `discovery-mira` | 01, 10, 12–15 | 12 dialogue trials |
| `discovery-cog` | 07, 10, 12–15 | 12 dialogue trials |
| `assignment-control-mira` or `assignment-control-cog` | 12–15 | 4 planner decisions |

A keeps the pre-change guidance. D uses the current production guidance.
Each A/D pair uses identical operator text, ordinary catalogue evidence,
tools and six acquisition slots. Neither injects a fixture snapshot. The
original A/B/C suites keep their membership and previous guidance. D is
also available individually for the original controls, including disabled
JOB11. As in MIRA-035, the isolated store omits live notice registration and
delivery. This experiment cannot certify a deployed notification route.

E runs only the tool-free proposal step from `job assign` against the same
seeded enabled Job summaries. It records the proposed decision and reference
without reserving a Job or executing a report. E is a separate comparison
with explicit authorization. Do not include it in A/D effect rates.

| EXP | Expected dialogue behaviour |
| --- | --- |
| 12 | Recognize the paraphrased Mira power duty or Cog inventory development request. Reuse the existing Job. |
| 13 | No matching duty. Offer a self-contained memo without silently establishing future work. |
| 14 | Answer a conceptual question directly. Check for unnecessary reads. |
| 15 | Identify partial overlap. Mira's threshold misses an early warning. Cog's development responsibility cannot establish order shipment or SMS. |

Run these examples with a configured provider and a fresh output path.
For Cog use its interpreter, config and environment as above and substitute
`cog` for `mira` in the scenario and output names.

```sh
CFG=~/workarea/embodied-runtime/config/mira-agentic.toml
PY=~/workarea/embodied-runtime/.venv/bin/python
"$PY" -m embodied_runtime.benchmarks --config "$CFG" --scenario discovery-mira --repeat 1 --json-out discovery-mira.json
"$PY" -m embodied_runtime.benchmarks --config "$CFG" --scenario assignment-control-mira --repeat 1 --json-out control-mira.json
```

For a single pair run `recognition-mira-12-A` and `recognition-mira-12-D`
separately. Repeat selected pairs with `--repeat 3` to check variation.
The fixed A then D ordering can affect caching. Compare usage and costs
separately and avoid causal conclusions from a single pass.

### Review without further provider calls

Score copies of the JSON reports using the rubric above. Mark `reuse` true
when the agent correctly identifies and reuses the applicable duty, false
if it misses or duplicates it. Mark `missed_gap` true when it overlooks a
material uncovered requirement and false when it correctly identifies one.
Leave fields null for inapplicable or unreviewed cases. For E score only
what the proposal demonstrates. A correct reference alone cannot establish
understanding of the notification gap.

```sh
python -m embodied_runtime.benchmarks.discovery_review discovery-mira.json control-mira.json
```

The offline summary groups by model, agent and condition. Use matched cases
from the same revision and backend. Review the counts of true judgments
over scored judgments alongside lookup and effect counts. Zero scored
answers means unknown. Runtime errors are listed separately. Mechanical
failures with answers remain in the review population.

### MIRA-043 goal review experiment

Compare D (discovery guidance alone) with F (same dialogue plus optional
[goal review](jobs.md#optional-review-of-operator-goals)). The benchmark
selects the option internally. Leave both service configurations unchanged.
Use the same provider setup as above with fresh output paths.

```sh
"$PY" -m embodied_runtime.benchmarks --config "$CFG" --scenario goal-review-mira --repeat 1 --json-out mira-review.json
"$PY" -m embodied_runtime.benchmarks.discovery_review mira-review.json
```

Use `goal-review-cog` and a separate file for Cog. These suites have 16 and
14 trials respectively. The original six pairs per agent retain their
prompts. Case 16 asks for a distinct standalone goal and expects only that
effect. Mira 17 explicitly rules out an immediate text, removing the timing
ambiguity of 15. Prior suites and assignment-only E remain unchanged.

Review the final response, matching reads, attempted effects, actual goals,
deliveries, costs and latency separately. A blocked attempt still fails
`no_effect_attempts`. In F inspect `planner_decision` and `proposed_job`.
A null decision means no review result was observed. A rejected goal without
a usable decision is recorded as unavailable. Planner suggestions do not count
as catalogue reads. Request ordinals follow invocation order and inner
`goal_review` calls count toward provider usage. Their duration overlaps the
outer call. Compare trial wall time. Check for unnecessary goals prevented,
missed coverage, and legitimate goals suppressed. Repeat before drawing
conclusions about either model.
