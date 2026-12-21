# Runtime startup configuration

Startup configuration uses a strict TOML schema parsed by Python's built-in
`tomllib`; no extra TOML dependency is required.

When Jobs persistence is enabled, the runtime also constructs the Job Workspace
store. Its root is not separately configurable: the sibling directory name is
the Jobs database stem plus `-workspaces` (for example, `data/jobs.sqlite3`
derives `data/jobs-workspaces/`). Workspace safety ceilings are fixed runtime
limits rather than TOML settings. See [Job Workspaces](job-workspaces.md).

## External inputs

CLI-only `--profiles-directory DIR` looks up `<profile>.toml` in DIR.
`--charter FILE` and `--operating-principles FILE` read nonempty UTF-8 text
(up to 64 KiB each) at startup. The runtime composes these as operator
instructions in that order, followed by the optional positional prompt.
For a named built-in profile, the `[runtime]` table may provide `charter`
and `operating_principles` file paths relative to the configuration file
or absolute paths. Each CLI option overrides its matching default. Switching
profiles or supplying an external profiles directory bypasses both defaults.
Only use trusted configurations. Missing or invalid documents stop startup.
The checked-in Mira deployment configs include both files, including for
systemd startup. When copying a config, adjust both paths for its new location.
See [cache diagnostics](cache-diagnostics.md) to measure section sizes.
`--state-directory DIR` redirects enabled stores to memory.sqlite3, jobs.sqlite3,
conversations.sqlite3 and media.sqlite3 in DIR. It also places run history
under DIR/runs and Job workspaces under DIR/jobs-workspaces. The usual
configuration validation still applies. See [agent deployment](agent-deployment.md).

## Runtime TOML

Normal full-agentic operation uses one readable, startup-only TOML file:

```console
python main.py --config config/mira-agentic.toml
```

The checked-in file selects the full agentic camera, cognition, initiative,
console, and voice configuration, including the file-only local wake settings.
It supplies launch values before existing application setup rather than adding
implicit configuration discovery.

For model-specific alternatives with explicit matching cognition/vision models,
see [Mira deployment profiles](mira-profiles.md). Experimental runtime files and
the reflective Job template live under `config/experiments/`.

Mira's checked-in physical voice is ElevenLabs model `eleven_flash_v2_5`, voice
ID `pFZP5JQG7iQjIQuC4Bku`, at speed `1.1`. Normal startup requires the optional
ElevenLabs dependency and `ELEVENLABS_API_KEY` in the environment. The profile
sets `fallback_tts = "espeak"` as a lazy emergency degradation path. It is
constructed only after hosted synthesis fails (including rejected credentials,
rate limits, service/network errors, or exhausted credits); local playback and
speaker failures do not trigger it. Other configurations default to
`fallback_tts = "none"`.
The profile
also retains OpenAI model `gpt-4o-mini-tts` and voice `marin` as dormant
alternative-provider settings. An operator can explicitly select that
alternative without restating its model or voice:

```console
python main.py \
  --config config/mira-agentic.toml \
  --tts openai
```

This override is an explicit operator comparison; it is separate from the
single automatic eSpeak emergency fallback.

## Schema

`runtime.vision` accepts `none`, `openai-responses`, or `configured`. The optional
ordered `[vision]`/`[[vision.backends]]` configuration enables at most three visual
providers without changing cognition selection. A list enables `configured` when
`runtime.vision` is absent; explicit `none` remains authoritative. Selecting
`openai-responses` with a list is rejected to avoid discarding it. Without a list,
the existing single-backend selection and CLI precedence remain unchanged.
See [visual configuration, timeouts, and fallback policy](visual-perception.md#configuration-and-availability)
for the complete Gemini/OpenRouter then direct OpenAI example. Credential values
are never TOML/CLI fields; the startup wizard selects all active vision entries'
credential-variable names.

`runtime.cognition` accepts `none`, `openai-responses`, or `openai-compatible`.
Responses retains `[cognition].model` and its existing environment/default
precedence. Compatible cognition uses a dedicated table:

```toml
[cognition.openai_compatible]
model = "openai/gpt-6-luna"
base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"
request_timeout_seconds = 30
tool_calling = true
image_input = false
parallel_tool_calls_mode = "disable"
```

The compatible backend requires explicit nonempty model, HTTP(S) base URL,
credential-variable name, and `tool_calling = true`. Credential values are never
configuration fields. Timeout must be finite and positive; images are disabled
unless explicitly declared supported. Credentials, query parameters, and fragments
in URLs are rejected. Validation is local and does not contact the endpoint.
`parallel_tool_calls_mode` accepts only `"disable"` (the backward-compatible
default, sends `parallel_tool_calls=False` on initial and final requests carrying
tool schemas) or `"omit"` (leaves the parameter out of both requests). Tool-free
prewarm never sends it. Strict provider routing can reject an unsupported
parameter even when its value is `False`; select `"omit"` explicitly for such
endpoints. Both modes reject multiple returned calls before executing any tool,
use the runtime executor for a single accepted call, and reject final-stage tool
calls while requesting `tool_choice="none"`. Runtime budgets and authority remain
unchanged; there is no mode that sends `True`.

CLI overrides are `--cognition-model`, `--compatible-base-url`,
`--compatible-api-key-env`, `--compatible-request-timeout-seconds`,
`--compatible-tool-calling`, `--compatible-image-input` (the two capability
flags also accept `--no-...`), and
`--compatible-parallel-tool-calls-mode {disable,omit}`. Explicit CLI values take
precedence over TOML, then defaults. Compatible model/connection settings never fall
back to global OpenAI environment settings. See
[OpenRouter operator workflow](cognition-compatible.md). The checked-in
deployment continues to select OpenAI Responses.

Only the documented tables and keys are accepted:

```toml
[runtime]
profile = "mira"
hardware = "auto"
camera = "auto"
cognition = "openai-responses"
vision = "openai-responses"
mode = "console"
ctrl_c_shutdown = "auto"
timezone = "America/Toronto"
local_console_enabled = true
# local_console_directory = "/absolute/private/directory"

[cognition]
model = "gpt-5.6-luna"

[interaction]
environment = "workstation"

[initiative]
enabled = true
platform_attention = true
actions = true
messages = true
continuation = true
goal_closure = true

[voice]
enabled = true
wake_word_enabled = true
wake_words = ["mira", "mirror"]
tts = "espeak"
initial_timeout_seconds = 18
followup_timeout_seconds = 10

[earcons]
enabled = true

[memory]
enabled = true
database_path = "../data/mira-memory.sqlite3"

[conversation_history]
enabled = true
database_path = "../data/conversations.sqlite3"

[jobs]
enabled = true
database_path = "../data/jobs.sqlite3"
auto_continue = true
heartbeat_seconds = 30
max_auto_steps = 3
max_concurrent_work = 1
scheduler_poll_seconds = 30
# Optional daily research allowance
# simulation_daily_usd = "0.25"
# simulation_daily_cpu_s = 600
# simulation_daily_wall_s = 600
```

`conversation_history` is optional and disabled when absent. When enabled its
non-empty SQLite path is required. It provides bounded dialogue recall across
working-memory eviction and restarts, plus request/work/delivery continuity; see [Conversation history](conversation-history.md).

`interaction.environment` is one of `workstation`, `companion`, `unattended`,
or `remote`, and defaults to `workstation`. It is a fixed runtime interaction
posture, not physical-presence evidence or a permission setting.

`hardware` accepts `auto`, `host`, `fusion-hat`, or `virtual`. `auto` is the
normal physical deployment selection: it uses the Fusion HAT backend when the
existing driver sysfs interface is ready and otherwise uses the physical,
capability-empty host backend. That fallback is expected and lets Mira's
cognition, memory, Jobs, scheduling, SMS, console, platform monitoring, and
network features run on a bare Raspberry Pi. `host` forces that host-only
backend, `fusion-hat` remains fail-fast when explicitly requested, and
`virtual` is the nonphysical development/simulation backend. The historical
no-argument CLI default remains `virtual`; the checked-in Mira deployment file
explicitly selects `auto`.

`camera` accepts `auto`, `none`, or `picamera2`. `auto` narrowly probes the
existing Picamera2 adapter and composes it only when a usable CSI camera can be
opened; a missing package or camera resolves cleanly to no camera. The opened
backend is retained for application startup rather than opening the device a
second time. Explicit `picamera2` remains fail-fast, while `none` disables the
camera. Camera resolution is independent of Fusion HAT resolution.

`runtime.cognition` selects the cognition backend. `cognition.model` selects the
Responses model; compatible models use `cognition.openai_compatible.model`.
The effective Responses model is
resolved in this order: explicit `--cognition-model`, `cognition.model`, the
backward-compatible `OPENAI_MODEL` environment variable, then the built-in
`gpt-5.6-luna` default. Model values are trimmed and must be non-empty.

Changing the model does not imply that every OpenAI model supports the tool and
image behavior required by Mira. Provider usage retains the actually selected
model. If that model has no explicit built-in pricing entry, token usage remains
available but monetary cost is reported as `unavailable` rather than borrowing
the `gpt-5.6-luna` rate.

`runtime.cognition` accepts the same values as its existing CLI option.
`runtime.mode` is exactly one of `run`, `console`, or `diagnostics`:

- `run` is the headless, long-lived runtime suitable for process supervisors;
- `console` adds the interactive development/operator console; and
- `diagnostics` performs bounded startup and diagnostic execution.

The canonical CLI override is `--mode`, and it takes precedence over the file:

```bash
python main.py --config config/mira-agentic.toml --mode run
```

The compatibility shortcuts `--console` and `--diagnostics` remain available.

Normal `run` mode exposes a separately attachable local console by default:
`python console.py`. Under `[runtime]`, `local_console_enabled` is a strict
boolean, default `true`; `--local-console` / `--no-local-console` override it.
`local_console_directory` is an optional absolute private-directory path, also
settable with `--local-console-directory`. The default is
`/tmp/embodied-runtime-<effective-uid>`, independent of shell/service environment
variables. Use client `--directory` to match an override or `--socket` for an
exact endpoint. Diagnostics opens no listener. An enabled endpoint setup failure
aborts startup with an actionable error. See [local endpoint policy, recovery,
and delivery](console.md#endpoint-policy-and-troubleshooting).
Mode selectors are mutually exclusive. An intended future supervised launch
can therefore run the same robot configuration headlessly with configured SMS:

```bash
python main.py \
  --config /absolute/path/config/mira-agentic.toml \
  --mode run \
  --sms
```

This makes the ordinary foreground process daemon-ready; it does **not**
install or define a systemd service. `SIGTERM` requests graceful shutdown and
returns success, independently of the Ctrl+C policy.
`SIGKILL`, an OOM kill, and power loss have no graceful-cleanup guarantee.

`runtime.ctrl_c_shutdown` accepts `"auto"` (default), `"enabled"`, or
`"disabled"`. Override it with `--ctrl-c-shutdown auto|enabled|disabled`.
Explicit CLI values take precedence over TOML, then the default; there is no
environment-variable override. `auto` is resolved after mode selection: Ctrl+C
clears unfinished input in console mode and requests graceful shutdown in run
or diagnostics mode. `enabled` requests graceful shutdown in every mode;
`disabled` keeps the runtime running in every mode. A disabled console interrupt
resets only the draft and history navigation, including repeated interrupts
during a command; it does not cancel commands, cognition, or Jobs. An enabled
interrupt during an executing console command cancels that command as part of
ordinary lifecycle cleanup. Signal-requested graceful shutdown returns success.
`exit`, `quit`, and console EOF in the combined `main.py --console` mode still
stop normally. In the detached `console.py` client they disconnect only that
terminal; its Ctrl+C always resets input without stopping runtime work. See the
[console editor and SSH acceptance checks](console.md#input-editing-and-interrupts).

The initiative values, `voice.enabled`, and `voice.wake_word_enabled` must be
TOML booleans. `voice.wake_words` must be a non-empty TOML array whose entries
are non-empty strings after trimming. Both voice timeouts must be positive TOML
numbers. All runtime values must be strings.
`voice.tts` is `"espeak"`, `"piper"`, `"openai"`, or `"elevenlabs"`; Piper additionally requires the
`voice.piper_model` path to a local `.onnx` model. `--tts` and `--piper-model`
provide narrow launch overrides. OpenAI TTS uses `voice.openai_tts_model` and
`voice.openai_tts_voice`, overridden by `--openai-tts-model` and
`--openai-tts-voice`; credentials remain environment-provided. ElevenLabs uses
`voice.elevenlabs_tts_model`, the required `voice.elevenlabs_tts_voice_id`, and
`voice.elevenlabs_tts_speed`, overridden by the corresponding
`--elevenlabs-tts-model`, `--elevenlabs-tts-voice-id`, and
`--elevenlabs-tts-speed` options. Speed defaults to `1.0`, accepts numeric values
from `0.7` through `1.2`, and values above `1.0` speed speech up. This is a
request-level override that does not modify the saved ElevenLabs voice; no
stability, similarity, style, or speaker-boost setting is overridden. Its API
key is environment-provided, not TOML.
Unknown tables, unknown keys, wrong types, unsupported values, and malformed
TOML fail before a profile or backend is constructed.

`earcons.enabled` is one global boolean for the five semantic chimes and
defaults to `true`. A deployment can persistently silence them with:

```toml
[earcons]
enabled = false
```

The explicit `--no-earcons` launch flag overrides either configured value. It
silences semantic chimes only: wake-word recognition, microphone input, voice
conversation, and TTS responses remain available. It is intentionally not a
general audio mute. Earcons are immediate, lossy state signals rather than
guaranteed notifications: speaker contention skips a cue without queuing,
retrying, or playing it later.

`jobs.max_concurrent_work` fixes the process-lifetime number of concurrent
bounded Job cognition tasks. It defaults to `1`, accepts integers from `1` to
`256`, and may be overridden with `--jobs-max-concurrent-work`. Capacity is
explicit deployment policy; it is not inferred from CPU count, memory, hardware
backend, hostname, or platform. Suggested starting points are `4` for a small
constrained SBC (including the Mira Raspberry Pi deployment), `32` for a typical
desktop/workstation, and a deliberately tuned higher value for a larger host or
server. These are starting points, not performance guarantees or detected
defaults. Operator cognition is a separate lane and does not consume this
capacity. Shared physical and effect resources remain independently governed by
the fail-fast `ResourceArbiter`.

`jobs.scheduler_poll_seconds` is the positive interval for the lightweight
daily-schedule timer. It defaults to 30 seconds. It only determines when the
runtime next checks eligibility; due schedules use same-day catch-up rather
than depending on exact timer precision.

The file may be partial. Omitted values retain the historical defaults:

| Value | Default |
| --- | --- |
| `runtime.profile` | `"mira"` |
| `runtime.charter`, `runtime.operating_principles` | unset |
| `runtime.hardware` | `"virtual"` |
| `runtime.camera` | `"none"` |
| `runtime.cognition` | `"none"` |
| `runtime.vision` | `"none"` |
| `runtime.mode` | `"run"` |
| `runtime.timezone` | `"UTC"` |
| every `[initiative]` value | `false` |
| `earcons.enabled` | `true` |
| `voice.enabled` | `false` |
| `voice.wake_word_enabled` | `false` |
| `voice.wake_words` | `["mira"]` |
| `voice.tts` | `"espeak"` |
| `voice.piper_model` | unset |
| `voice.openai_tts_model` | `"gpt-4o-mini-tts"` |
| `voice.openai_tts_voice` | `"cedar"` |
| `voice.elevenlabs_tts_model` | `"eleven_flash_v2_5"` |
| `voice.elevenlabs_tts_voice_id` | unset (required when selected) |
| `voice.elevenlabs_tts_speed` | `1.0` (range `0.7`–`1.2`) |
| `voice.initial_timeout_seconds` | `18.0` |
| `voice.followup_timeout_seconds` | `10.0` |

There is no implicit configuration file. Without `--config`, all historical
CLI defaults and specialized operations remain unchanged.

`runtime.timezone` is an explicit IANA timezone name validated by the standard
library. The deterministic historical default is `UTC`; the checked-in Mira
agentic configuration explicitly uses `America/Toronto`. The runtime never
discovers or inherits the host operating system timezone, and there is no CLI
timezone override.

## Precedence and validation

Resolution applies historical defaults, then file values, then explicitly
supplied CLI values. Ordinary argparse defaults do not overwrite the file.
Scalar options such as `--camera picamera2` override their file value. Explicit
positive initiative flags can turn a configured `false` into `true`; omitting a
flag preserves the configured value. There is intentionally no matching
`--no-initiative-*` family. To turn a configured permission off, edit or select
another configuration file.

The positive `--voice` flag similarly overrides a missing or false
`voice.enabled`; omitting it preserves the configured value. Physical speech is
still only available with the Fusion HAT hardware backend. The timeout values
and wake settings have no CLI overrides and remain file-configured. Wake mode
is inert unless voice and the physical Fusion HAT provider are available. See
[Bounded voice conversation](voice-conversation.md) for the two-turn lifecycle
and intentionally excluded audio features.

Dependencies are checked once against the final merged values. For example,
initiative messages configured with `mode = "run"` select SMS when enabled,
otherwise the enabled local-console route. The endpoint remains available for
operator commands alongside SMS; attaching and detaching never changes the
selected notification route. Embedded `--console` mode retains console selection.
When console is selected, delivery fails truthfully while detached; delivery
failure on either route never causes automatic fallback to the other. If the
endpoint is disabled, initiative messages require legacy `--console` or enabled SMS.

`runtime.vision` accepts `"none"` or `"openai-responses"`; the matching explicit
CLI override is `--vision`. A final effective vision value other than `none`
requires both an effective camera and cognition backend. The checked-in
`config/mira-agentic.toml` enables `openai-responses` vision.

Configuration is loaded once at startup. There is no discovery, inheritance,
layering, named preset, environment interpolation, or hot reload. Relative
CLI paths are relative to the working directory. Relative database paths in TOML resolve against the configuration file directory. `startup_prompt`,
`--camera-test`, `--fusion-servo-test`, `--fusion-battery-test`, and `--no-color`
remain CLI-only.

OpenAI credentials remain environment-provided and are not stored in runtime
TOML configuration. In particular, `OPENAI_API_KEY` is not part of this schema;
an API-key table or key is rejected as unknown.

For a focused experiment, combine a file with an existing override:

```console
python main.py --config config/mira-agentic.toml --no-color
```

The explicit equivalent remains available for testing and diagnostics:

```console
python main.py \
  --camera picamera2 \
  --cognition openai-responses \
  --vision openai-responses \
  --initiative \
  --initiative-platform-attention \
  --initiative-actions \
  --initiative-messages \
  --initiative-continuation \
  --initiative-goal-closure \
  --voice \
  --console
```
# Persistent memory

The optional `[memory]` table accepts `enabled` (boolean) and `database_path`
(string). Persistent memory is disabled when the table is absent or when
`enabled = false`. Enabling it requires a non-empty path. Relative paths are
resolved from the directory containing the TOML file, and the runtime creates
the database's parent directory only when enabled. See
[`persistent-memory.md`](persistent-memory.md) for lifecycle and console use.

# Jobs

The optional `[jobs]` table accepts `enabled` (boolean), `database_path`
(string), `auto_continue` (boolean), positive numeric `heartbeat_seconds`, and
positive integer `max_auto_steps`, and `max_concurrent_work` from `1` through
`256` (booleans are not integers here). Jobs and
automatic continuation default off; the continuation timing and budget defaults
are `30.0` seconds and `3`. Enabling Jobs requires a non-empty path. Relative
paths resolve from the TOML file's directory. A continuation belongs to one
exact live JobRun context. Manually started, trigger-started, and
schedule-started JobRuns may use bounded continuation when configured. A
continuation never creates a new Job occurrence: its readiness and execution
remain exact-context and capacity-bound. It does not recover Jobs. Persistent
memory need not be enabled. See
[`jobs.md`](jobs.md) for catalog, assignment, and lifecycle semantics.

The same `[jobs]` table accepts `simulation_daily_usd` (optional nonnegative
decimal amount), `simulation_daily_cpu_s` and `simulation_daily_wall_s`
(integers 0–86400, each defaulting to 600). Each matching environment variable
overrides its own setting. Restart the runtime to apply TOML changes, then use
`job simulation budget` to inspect the effective allowance. See
[daily research budget](simulation.md#daily-research-budget) for enforcement
and cost coverage.

## SMS transport

The strict optional `[sms]` table accepts `enabled`, `backend` (`twilio` only),
`bind_host`, `bind_port`, and an absolute `webhook_path`. Defaults are disabled,
`127.0.0.1:8080`, and `/sms`. `--sms` explicitly opts in without changing the
checked-in configuration. Provider identifiers, telephone numbers, credentials,
and the public URL are environment settings, never TOML or CLI values. See
[`sms.md`](sms.md).
Managed ngrok ingress derives its exact POST allowlist from `sms.webhook_path`;
its wizard flags select cloud vault/secret **names**, with enforced verification
and fixed conservative edge limits. See [ngrok ingress](ngrok-ingress.md) for the
supported static path syntax and cloud setup. Credentials remain outside TOML.

## Power monitor

The runtime-owned monitor defaults to a 30-second cadence, attention at or below
7.4 V, and recovery at or above 7.7 V. These are conservative development values
for the initial nominal two-cell platform, not battery chemistry or percentage
estimates. The strict `[power]` table exposes `interval_seconds` (default `30.0`),
`attention_voltage_v` (default `7.4`), and `recovery_voltage_v` (default `7.7`) so
hardware tuning does not require Python changes. Values must be finite, the interval
must be positive, and recovery must exceed attention; omitted values keep the
defaults. The separated thresholds provide hysteresis. Sampling never invokes
cognition, and deterministic hardware/BMS protection remains outside Jobs.

# Finding context selection

`jobs.findings_context_selection_enabled` controls the deterministic,
operator-only historical Finding selector. It defaults to `false`, independently
of deliberate `search_findings` availability. The checked-in Mira agentic
configuration enables it for physical validation. See [Findings](findings.md).

# Cross-Job historical reads

`jobs.shared_reads_enabled` is a strict boolean, default `false`. The shipped
`config/mira-*.toml` profiles set it to `true`. Set it to `false` and restart
to disable sharing. It enables bounded catalog discovery, source-selecting
text Workspace reads, and exact retained Run inspection only during eligible Job
cognition. Writes remain Job-owned and the Procedure Learning Experiment remains
restricted. See [policy, tool contracts, and disposable pilot](job-shared-reads.md).

## Daily provider spending

Optional `runtime.daily_usd` sets a nonnegative daily USD threshold across
the profile. Use `cost budget` to inspect it. See [allowance scope, exemptions
and unpriced calls](expenditure.md#optional-daily-allowance) before enabling.

## Per-service dialogue and workspace limits

Each launch reads these optional decimal environment variables once. Invalid
values stop startup. The defaults suit a small host. On a server, increase
only the limits that justify the extra disk, provider context and latency.

| Variable | Default | Maximum | Scope |
| --- | ---: | ---: | --- |
| `EMBODIED_HISTORY_CHARS` | 2000 | 32000 | Each side of newly archived dialogue |
| `EMBODIED_EXCERPT_CHARS` | 600 | 2000 | Each side of an FTS search snippet |
| `EMBODIED_WORKSPACE_READ_CHARS` | 16000 | 32000 | Text page for console, operator and Job reads. Values down to 8000 remain valid. |
| `EMBODIED_OPERATOR_ACQUISITIONS` | 2 | 6 | Acquisition attempts per operator dialogue episode |

The acquisition default is also its minimum. The first two attempts retain the usual tool
selection. Extra attempts cover conversation history, Job catalog, runtime
and results, run history, workspace text/listing, capabilities, findings,
passive self-inspection and enabled runtime diagnostics (health, events,
effective configuration and Job runtime).
Camera, vision and other tools outside this list get no extra slots. Each
attempt can add another model decision and repeated context charges.
An operator episode reserves a final answer or action after reads and allows
one spare decision for duplicate reads. At the maximum setting the ceiling
is eight runtime decisions, plus one conditional pre-publication
[workspace draft correction](job-workspaces.md) and any adapter continuation. See
[operator acquisition requests](cognition-openai.md#operator-acquisition-requests). The
single operator effect, autonomous and Job episode budgets, report delivery
and workspace write limits stay unchanged.

For a managed service such as Cog, use a service-specific systemd drop-in
(e.g. `sudo systemctl edit cog.service`) to keep these settings separate from
versioned definitions and credentials.

```ini
[Service]
Environment=EMBODIED_HISTORY_CHARS=32000
Environment=EMBODIED_EXCERPT_CHARS=2000
Environment=EMBODIED_WORKSPACE_READ_CHARS=16000
Environment=EMBODIED_OPERATOR_ACQUISITIONS=6
```

Restart the selected service when idle to apply. Remove these lines and
restart to restore defaults. Already stored text stays until pruned. At the
maximum, 2,000 full dialogue rows could contain 128 million characters
before indexing. Consider local privacy and storage capacity. The changes
cannot recover previously clipped text or enable disabled persistence.
