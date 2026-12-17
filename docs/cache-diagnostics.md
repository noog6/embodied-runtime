# Measuring prompt reuse (MIRA-013)

## Offline comparison

Run from the checkout with the development environment activated.

```sh
python -m scripts.measure_prompt_cache
```

The harness loads the standard Mira startup documents, supplies virtual hardware,
a temporary Job database with five synthetic results and a scripted Responses
client. Two operator turns use the real evidence and catalog tools. No network
calls, robot services, installed databases or API keys are needed. The synthetic
clock advances between requests. Token counts and costs are unknown offline.

## Live measurements

The optional switch is off by default. For a normal foreground session, prefix
the existing launch command with `EMBODIED_CACHE_DIAGNOSTICS=1`. For example,
when the service is stopped and the robot is ready for a normal start, use

```sh
EMBODIED_CACHE_DIAGNOSTICS=1 python main.py --config config/mira-agentic.toml
```

For systemd, set `Environment=EMBODIED_CACHE_DIAGNOSTICS=1` under
`[Service]` in a service drop-in and restart at a suitable time. Inspect
`journalctl -u mira.service -g '\[CACHE\]'` or the runtime log. Remove the
setting and restart to stop measuring. The switch adds no provider calls or
cache options. Normal runtime activity still uses configured providers.

## Reading the log

Each completed measured cognition call emits a JSON record prefixed by
`[CACHE]`. Prewarm is excluded. Compare records in one backend instance.

- `sample` and `compared_to` follow submission order within a backend.
  The baseline is the last submission in the same request family and stage,
  even if another Job submitted it or it failed. Concurrent calls can finish
  out of order. Responses `ordinal` links to the existing provider log.
- `sections` measures rendered instruction characters including separators.
  `startup` combines charter, principles and any positional prompt. Numbered
  parts in autonomous follow-ups identify ordered renderer fragments whose
  positions can shift with optional context. Messages, images and tool schemas
  are outside the instruction count.
- `unchanged_chars` counts whole sections with identical labels and content.
  Divide by `instruction_chars` to estimate the unchanged share of this request.
  A section with one edit counts entirely toward `changed_chars`. A matching
  measurement can still describe temporarily unchanged live data.
- `first_difference` and `changed_sections` identify section changes.
  `prefix_chars_min` measures matching leading blocks of 64 characters, capped
  at 65,536. A matching partial last block counts its actual length. This
  describes local instructions only. Provider rendering and cache eligibility
  can differ. Check `tools_changed` and `tool_fingerprint` separately.
- `read_tokens` and `write_tokens` come from the provider's usage details.
  `ordinary_tokens` is the remaining input. Missing values are null and
  explicit zeros stay zero. Inconsistent totals or unavailable rates suppress
  the breakdown in `estimated_usd`. Rates use the runtime's built-in catalog.
  Compatible endpoints have no built-in rate. Check actual charges separately.
  An omitted cache field also leaves that field unknown in run totals.

The comparator keeps at most 12 previous snapshots of keyed digests and
section labels. Fingerprints change across backend instances. The measurement
records contain lengths, labels, counts and cost estimates without prompt text,
tool arguments, results, credentials or sensor readings. Ordinary logging and
conversation retention policies still apply.

## Comparing prompt layouts and cache modes

Mira uses stable-first ordering and explicit cache breakpoints on normal
service and foreground launches. No service drop-in is required. Diagnostic
logging remains off unless enabled separately.

Ordering defaults to `stable-first` across text cognition. With no cache
override, recognized models on the standard OpenAI Responses endpoint use
`explicit`. Other models, custom base URLs and compatible backends keep
`provider-default`. To restore the previous behavior, set both variables
as in the first row and restart. Remove the overrides to use the new defaults.

| EMBODIED_PROMPT_ORDER | EMBODIED_PROMPT_CACHE | Purpose |
| --- | --- | --- |
| original | provider-default | Previous behavior |
| stable-first | provider-default | Measure ordering alone |
| stable-first | explicit | Mira default |
| stable-first | disabled | Request explicit-only caching without a marker |

`stable-first` moves complete renderer-labelled guidance sections ahead of
live context. The relative order of live sections stays intact. Tool schemas,
tool availability and acquisition limits still come from the runtime.
`provider-default` sends no cache options. Other modes require direct OpenAI
Responses cognition with a recognized GPT-5.6 through 5.9 or GPT-6 series
model identifier. Compatible endpoints can use ordering alone.

The `explicit` and `disabled` modes pass explicit-only options through the SDK's
`extra_body`. See the [Responses prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching/).
Only `explicit` places a breakpoint on the stable developer input. Live state
and the original user message follow it. A request without a labelled stable
prefix gets no marker. On a tool continuation, the previous response retains
developer input. A refreshed snapshot supersedes earlier state, omitting an
identical inherited prefix and adding no marker. This can affect total input
usage. A rejected request is never replayed with another mode.

Try the layout offline first.

```sh
EMBODIED_PROMPT_ORDER=stable-first EMBODIED_PROMPT_CACHE=explicit python -m scripts.measure_prompt_cache
```

For a foreground test with the service stopped, choose one row per launch.

```sh
EMBODIED_CACHE_DIAGNOSTICS=1 EMBODIED_PROMPT_ORDER=stable-first EMBODIED_PROMPT_CACHE=explicit \
  python main.py --config config/mira-agentic.toml
```

Repeat the same short question three times in each session, for example
`ask What is your purpose? Answer in one short sentence. Do not use any tools.`
Keep model, profile and tools constant. Compare the first call with subsequent
calls. Check answer quality and tool behavior as well as latency and total
estimated cost across all calls. Allow scheduled Jobs to run normally.

- `prompt_order` and `stable_prefix_chars` describe the local layout and
  candidate prefix. On Responses, `cache_mode` and `breakpoint_chars` report
  the selected mode and length actually marked on that request. Only provider
  usage can establish how many tokens were read or written.
- For Job work, `job_id`, `run_id` and `step` identify the occurrence and
  acquisition depth. When the previous matching sample belongs to a different
  run, `same_job` gives its run ID, sample reference and comparison metrics.
  Compare the same Job, family, stage and step across runs even if other Jobs
  intervened. The backend keeps up to 48 additional snapshots for this purpose.
  Restarting clears both comparison histories.
