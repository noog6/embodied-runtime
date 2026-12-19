# Startup and deployment

The runtime remains an ordinary foreground Python process. `--mode run` waits
for work, handles systemd's normal `SIGTERM`, shuts down gracefully, and exits
zero. Console and diagnostics modes remain operator-facing alternatives. The
**Startup Wizard** only deploys and manages that process; the runtime does not
know that systemd is its parent.

For separate agent repositories and isolated state, see [agent deployment](agent-deployment.md).

The standard Mira service reads both instructions from its selected
`config/mira-*.toml` at each start. After updating an existing checkout,
`systemctl show mira.service -p ExecStart` can confirm the selected configuration.
A unit already using the updated config only needs a runtime restart. Custom
copies need the same [instruction settings](configuration.md#external-inputs).
See [cache diagnostics](cache-diagnostics.md) for opt-in measurements.

## Quick start

Python 3.13 or later is required. From the checkout root, install the package
and provider extras selected by your configuration, then activate the environment:

```sh
python scripts/setup_environment.py --config config/mira-agentic.toml
source .venv/bin/activate
```

Use your robot's configuration path for a custom deployment. Setup never starts
the runtime. It can also collect missing provider keys using protected local
storage and offer automatic loading in future Bash terminals. Run the exact
`source` commands it prints for the current terminal before launching; see
[credential setup](secrets.md#set-up-local-storage-and-delivery). For Pi system
packages, SMS extras, and read-only verification, see
[Python environment setup](#python-environment-setup).

For normal Mira operation, launch with its persistent configuration:

```sh
python main.py --config config/mira-agentic.toml
```

The [configuration reference](configuration.md) documents the strict TOML
schema, historical defaults, and explicit CLI override rules. Granular flags
remain available for focused experiments and diagnostics.
The [Mira deployment profiles guide](mira-profiles.md) covers model alternatives,
verification evidence, shared persistence, and the configurations under
`config/experiments/`. For provider setup, see [OpenAI text cognition](cognition-openai.md)
or [compatible cognition and OpenRouter](cognition-compatible.md); OpenRouter
requires an explicitly configured endpoint, credential variable, and tool-capable
model.

These separate launch alternatives use the historical development defaults,
including virtual hardware, when no configuration is supplied:

```sh
python main.py
python main.py "Good morning, Mira."
python main.py --diagnostics
python main.py --console
```

See the [console reference](console.md) for operator commands and shutdown,
and [command-line diagnostics](runtime-diagnostics.md#command-line-diagnostics)
for what the diagnostic reports describe. The default demo's presence-centering
reaction is documented in [Local reflexes](reflexes.md).

For hardware choices and the distinction between a robot profile, physical
hardware, and the virtual development body, see
[hardware selection](hardware/fusion-hat-plus.md#runtime-selection) and
[architecture](architecture.md).

For continuous foreground operation, use:

```sh
python main.py --config config/mira-agentic.toml --mode run
```

To connect from another local terminal as the same user, follow
[Attach to a running agent](console.md#attach-to-a-running-agent). That client
needs no API credentials and leaves the runtime and ongoing Jobs running when
you disconnect. The console guide also covers discovery, selecting among
multiple agents, recovery, and the combined console mode's shutdown behavior.

For a systemd service, continue with [installation discovery and review](#discover-and-review-an-installation).

## Python environment setup

The service wizard does not install Python dependencies. Prepare the environment
with the setup command in the [quick start](#quick-start) before deploying a
service. For another robot, use its configuration file (for example,
`config/theo-agentic.toml` with its matching `profiles/theo.toml`). The helper
creates `.venv` if absent and reuses an existing venv without clearing it.
`--venv PATH` selects a different environment. Config paths are relative to the
calling directory; the default venv is always in the script's checkout.

The helper installs the editable core package, resolves the configuration using
the runtime's own defaults, checks the robot profile, and installs only selected
provider extras. Both OpenAI and compatible cognition, and all current vision
backends, need the `openai` extra. Enabled voice selects its TTS extra; SMS selects
`twilio` (including aiohttp). Add `--with-sms` when the service will launch with
the matching SMS override. Disabled capabilities do not install provider extras.
Rerun setup after changing those selections; it does not remove old packages.

For a new Pi venv that needs OS-installed Picamera2 or HAT libraries, explicitly
add `--system-site-packages` on its first creation. Existing environments retain
their original policy; the helper refuses to change that policy implicitly.
It does not install OS packages, vendor libraries, audio tools, Piper model
files, services, or camera overlays. Follow the hardware and voice
setup guides for those dependencies.

Verify an existing installation without installing packages:

```sh
python3.13 scripts/setup_environment.py --config config/mira-agentic.toml --check
```

Normal interactive setup also offers to configure missing credentials selected
by the effective launch configuration: `OPENAI_API_KEY` for OpenAI cognition,
vision, or enabled OpenAI TTS (including compatible/configured backends that
use that variable), `OPENROUTER_API_KEY` for compatible cognition or any enabled
configured vision chain entry using that variable, and `ELEVENLABS_API_KEY` for
enabled ElevenLabs TTS. Custom credential variable names remain operator-supplied
environment variables. Disabled vision contributes no key requirement; disabled
voice or another TTS provider does not prompt for ElevenLabs. Each required
provider is handled independently, with a shared cognition/vision key handled
once. Hidden entry, protected storage, saved-key reuse, and
optional source lines in `~/.bashrc` are available for each. Existing environment
keys are preserved. No key is printed or validated against a provider. See
[credential setup](secrets.md#set-up-local-storage-and-delivery).

To configure credentials independently of dependency checks (including on a
machine with an unresolved wheel-tag check):

```sh
python scripts/setup_environment.py \
  --config config/opie-agentic.toml \
  --credentials-only
source ~/.config/embodied-runtime/elevenlabs.env
```

Use the config file from your host; `config/opie-agentic.toml` is an example of
a local robot configuration. If OpenAI was also saved, run
`source ~/.config/embodied-runtime/openai.env` too. Run the exact source commands
printed by setup in the current terminal before launching the runtime: the setup
subprocess cannot change its parent shell, even after enabling future Bash loading.

For an existing OpenRouter profile:

```sh
python scripts/setup_environment.py \
  --config config/mira-openrouter-gemini.toml --credentials-only
source ~/.config/embodied-runtime/openrouter.env
source ~/.config/embodied-runtime/elevenlabs.env
python main.py --config config/mira-openrouter-gemini.toml
```

This profile also enables ElevenLabs voice. Source each file saved by setup;
an already exported key needs no saved file.

`--credentials-only` needs an existing venv and core dependencies; it runs no pip
commands. Add `--replace-openai-key`, `--replace-openrouter-key`, or
`--replace-elevenlabs-key` to explicitly replace that provider's existing key,
with an interactive terminal and confirmation. Cancelling preserves the existing
key. After replacement, source that provider's file again. Unattended
runs and `--check` never prompt or write credentials. Credentials-only exits
nonzero if any required key remains missing; dependency status is separate from
credentials.

Checks run in the selected venv: `pip check`, core/provider imports, and offline
OpenAI asynchronous client construction with a dummy key. They make no provider
requests and do not verify real credentials, physical hardware, or service
health. A missing/broken dependency returns a nonzero exit status. No robot
process is started and no run history is created.

For a quick repair in an already active venv, install the declared extra rather
than an unbounded SDK version:

```sh
python -m pip install -e '.[openai]'
```

## Discover and review an installation

Run the wizard from any working directory:

```sh
python /path/to/embodied-runtime/scripts/startup_wizard.py
```

The script finds the repository by walking upward from its own resolved path.
It prefers the executable `<repo>/.venv/bin/python` and never silently selects
a system Python. Override it with `--python /absolute/path/python`. Config paths
may be supplied with `--config`; interactive setup prefers
`config/mira-agentic.toml`, while automation refuses an ambiguous set of config
files. All service paths are absolute, and paths containing spaces are quoted
as individual systemd command arguments.

Only top-level `config/*.toml` files are discovered. Model alternatives are
documented in [Mira deployment profiles](mira-profiles.md); experiments require
an explicit `--config config/experiments/NAME.toml`. The reflective Job template
is not a runtime configuration.

The resolved runtime profile supplies the default service name and description
(`mira.service` and `Mira Embodied Runtime`). `--service-name` accepts a
conservative lowercase identifier. `--user` selects an existing non-root Unix
account. Otherwise the current non-root user is used; under sudo, `SUDO_USER`
is preferred. Direct root use requires an explicit non-root user.

## External profiles and managed instances

All five automation commands accept either of the layouts below. Run the
wizard from a trusted checkout and pass the same layout options throughout
the service lifecycle. The wizard operator needs read access to the definition.
The service user needs read access to the checkout, interpreter, profile and
instructions, and write access to its private state. Check those permissions
as the service user before starting. The wizard leaves ownership unchanged.

### Existing state directory

For a separately maintained definition, create a private state directory and
stage the profile as `$PROFILES/<profile-id>.toml`. Use absolute paths for
the variables in this example.

```sh
"$PYTHON" scripts/startup_wizard.py render --python "$PYTHON" --user "$ACCOUNT" \
  --config "$PACKAGE/runtime.toml" --profiles-directory "$PROFILES" \
  --state-directory "$STATE" --charter "$PACKAGE/charter.md" \
  --operating-principles "$PACKAGE/operating_principles.md"
```

Pass the instruction files explicitly with external profiles. The CLI's
`--state-directory` selects the database paths for enabled stores and the
run history root. This direct launch leaves bootstrap reconciliation to the
operator. Existing deployments without overrides keep their original paths.

### Versioned instance

For an [initialized instance](agent-deployment.md), use its real root directory.
The manager owns the config, profile, instructions and state. Combining
`--agent-instance` with any of the five corresponding paths above is an error.

```sh
"$PYTHON" scripts/startup_wizard.py render --python "$PYTHON" --user "$ACCOUNT" \
  --agent-instance "$INSTANCE" --with-sms --with-ngrok --component all \
  --ngrok-domain "$HOST" --ngrok-twilio-vault "$VAULT" --ngrok-twilio-secret "$SECRET_NAME"
```

Use vault and secret **names** only. Follow [managed ingress](ngrok-ingress.md)
for credentials, checks and installation. Omit the SMS and ngrok options for
an offline deployment. Rendering inspects the published definition without
starting it. The unit runs `python -m embodied_runtime.agent run INSTANCE --service`
from the checkout, adding `--sms` when requested. Each start takes the instance
lock and verifies the current version before launching in run mode without colour.
Stop the runtime before updating an instance. Repeat checks after publication and
refresh affected credentials and ngrok configuration before restarting.

An instance has its own versioned data. Initializing one creates fresh state.
Keep using direct paths for an existing independent database directory until
you have planned a migration. Uninstalling services leaves runtime state intact.

## Automation commands

Each command accepts the common `--config`, `--python`, `--service-name`,
`--user`, `--with-sms`, and `--capture-env` options where relevant:

```sh
python scripts/startup_wizard.py check --user pi --with-sms
python scripts/startup_wizard.py render --user pi --with-sms --capture-env
python scripts/startup_wizard.py install --user pi --with-sms --capture-env
python scripts/startup_wizard.py status --user pi
python scripts/startup_wizard.py uninstall --user pi --yes
```

`check` validates the repository, interpreter, config/profile, account, exact
headless launch dependencies, required environment-variable presence, and the
rendered unit. It uses `systemd-analyze verify` when available, without writing
under `/etc` or changing a service. `render` prints only the unit, never secret
values. `status` performs read-only systemctl queries and prints useful
follow-up commands.

`install` writes the local administrator unit to
`/etc/systemd/system/<name>.service`, reloads systemd, and enables it at boot.
It does **not** start or restart the robot unless `--start` is explicitly
provided. An identical unit is current and idempotent. Replacing a different
unit requires `--force`; an already active changed service is not silently
restarted. Non-root operation invokes `sudo` only for installation and systemctl
mutations, using argument arrays rather than a shell.

`uninstall --yes` stops and disables the service, removes its unit, and reloads
systemd. It does not remove the checkout, configuration, databases, workspaces,
or run history. It also preserves the managed environment file unless the
separate `--purge-env` option is given.

## Service policy

The generated service directly executes:

```text
<venv-python> <repo>/main.py --config <absolute-config> --mode run --no-color
```

`--with-sms` adds `--sms` as a launch override without editing TOML. A config
that already enables SMS is treated as effectively enabled, though the command
line contains `--sms` only for the explicit override. Headless initiative
messaging is checked with the same launch dependency validator used by the
normal CLI.

The local Unix console listener is enabled by default in this headless workflow.
The operator attaches independently as the service user with `python console.py`
and leaves with `quit`, keeping the service running. The wizard/service rendering
does not need a terminal or an SSH `XDG_RUNTIME_DIR` and changes no supervision
policy for attachment. With SMS enabled, headless autonomous notifications keep
using SMS while the local console remains available; attach/detach never changes
that selection. Configure `[runtime] local_console_enabled = false` to
disable it, or set an absolute `local_console_directory` and matching client
`--directory`. See [console endpoint policy](console.md#endpoint-policy-and-troubleshooting).

The unit uses `Type=simple`, waits for network-online and sound targets, writes
stdout/stderr to journald, allows 30 seconds to stop, and uses
`Restart=on-failure` with a 10-second delay. Three starts within 300 seconds
trigger systemd's restart-loop protection. There is no `ExecStop`, alternate
kill signal, PID file, daemonization, session UID assumption, repository log,
or OOM policy. A clean stop therefore follows the Phase 1 SIGTERM path and
stays stopped.

Startup never runs `git pull`: restarting supervision must not deploy a
different revision. Updating the checkout remains an explicit operator action.

## Secrets and SMS

Provider requirements are calculated from the effective launch:

- OpenAI cognition, vision, or enabled OpenAI TTS requires `OPENAI_API_KEY`;
- compatible cognition requires its configured `api_key_env`;
- configured ordered vision requires each entry's `api_key_env`, deduplicated
  with other requirements; disabled vision contributes no variables;
- enabled ElevenLabs TTS requires `ELEVENLABS_API_KEY`;
- effective SMS requires `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_PHONE_NUMBER`, `MIRA_SMS_OPERATOR_NUMBER`, and `TWILIO_WEBHOOK_URL`.

Diagnostics report only `set` or `missing`. `--capture-env` is the explicit
request to copy only those allowlisted, required values from the current
process into `/etc/embodied-runtime/<name>.env`. The wizard rejects newline,
NUL, and other unsafe representations, stages the data in a mode-0600 temporary
file, and installs the final file mode 0600. Secret data is never placed in the
unit, subprocess arguments, output, or comparisons. The unit references the
file with `EnvironmentFile=` only when the effective launch needs provider
secrets and either capture was requested or a secure existing managed file is
being reused. A stale file is preserved but omitted when the launch needs no
secrets. Reused files must be regular, non-symlink files with no group/world
read or write permissions. With a secure managed file, later checks and
installs do not require the operator to re-source its secret values.

For a [vision chain](visual-perception.md), source both protected OpenRouter and
OpenAI credential files, plus the existing credentials needed by your deployment,
before `check` or a fresh `install --capture-env`. Capture requires every selected
variable and continues to write only the secure managed environment file. The
running runtime may still use a later vision entry if a primary credential is
missing; that degradation does not change the wizard's secure-capture requirements.

The application-facing interface remains environment variables. systemd
credentials could provide later hardening, but Phase 2 does not add
`LoadCredential` or provider-specific file APIs.

### Stable ngrok SMS ingress

`--with-ngrok --ngrok-domain <stable-hostname>` adds a sibling, profile-scoped
service; it never launches ngrok from the runtime. Managed ingress now requires
`--ngrok-twilio-vault NAME --ngrok-twilio-secret NAME` and always attaches an
enforced edge policy. Follow [ngrok ingress hardening](ngrok-ingress.md) for cloud
secret setup, plan limits, deployment commands, rollback and live acceptance.
For `mira`, the wizard owns:

```text
/etc/systemd/system/mira.service
/etc/systemd/system/mira-ngrok.service
/etc/embodied-runtime/mira.env
/etc/embodied-runtime/mira-ngrok.env
/etc/embodied-runtime/mira-ngrok.yml
/etc/embodied-runtime/mira-ngrok.state
```

The operator must install ngrok >=3.17.0 and <4 (current stable recommended),
select their assigned development or reserved domain, and create the cloud
Twilio verification secret first. The wizard neither installs ngrok nor changes
its global configuration. It rejects URLs, ports, credentials, paths, queries, and
fragments in `--ngrok-domain`. `--ngrok PATH` selects an executable explicitly.
The effective SMS bind address must be local or wildcard; wildcard listeners
are forwarded through loopback.

With `--capture-env`, `TWILIO_WEBHOOK_URL` is derived as
`https://<stable-domain><sms.webhook_path>` and written to the runtime's managed
environment. `NGROK_AUTHTOKEN` alone is written to the separate mode-0600 ngrok
environment. A first setup or changed endpoint requires capture, preventing a
stale managed Twilio URL. Render the non-secret artifacts with
`render --component ngrok` or all units/config with `render --component all`.
The mode-0644 state file contains only the exact configured public webhook URL.
It is compared independently from the YAML, so changing only `sms.webhook_path`
still requires runtime environment capture and now changes the edge policy too,
requiring an explicit ingress restart. Changing only the local upstream or cloud
secret reference does not require runtime capture. No provider credential is read
to make this decision.

The interactive wizard offers stable ngrok ingress after SMS is enabled, asks
for the executable, stable hostname and cloud vault/secret names, and displays
the local and public SMS URLs before installation. Its capture confirmation names both separately
scoped environment files. If explicitly asked to start an inactive deployment,
it starts Mira and then ngrok.

Both services are enabled independently and have no `Requires=`, `PartOf=`, or
`BindsTo=` relationship. ngrok uses bounded `Restart=on-failure`; its outage
does not stop Mira. `install --start` starts Mira first and ngrok second, but an
ngrok start failure is reported without rolling back Mira. Changed active
services are never restarted automatically; restart only the service reported
by the wizard.

During both `check` and `install`, the wizard runs
`ngrok config check --config <temporary-file>` before any installation writes.
It attempts parsing even without a token loaded; if the agent requires one,
source the protected token file and retry. Failures abort installation and raw
subprocess diagnostics are withheld. This parses configuration without starting
a tunnel; cloud policy compilation, entitlement and secret resolution still
require live acceptance. The temporary YAML contains the endpoint, domain,
upstream and secret-free policy; authentication remains independently
available to ngrok through the current process environment. The installed
`mira-ngrok.service` similarly loads `NGROK_AUTHTOKEN` exclusively from
`EnvironmentFile=/etc/embodied-runtime/mira-ngrok.env`, while
`mira-ngrok.yml` contains no authentication material. This environment-only
authentication contract was verified with ngrok v3.39.11 on the target
Raspberry Pi. The wizard never reads the protected token file to validate policy.

Credential selection is deterministic. If the protected ngrok environment file
does not exist, `NGROK_AUTHTOKEN` must be loaded and is installed. If it exists
and no token is loaded, it is reused—even when runtime capture is required for a
changed webhook. If a token is loaded with `--capture-env`, explicit capture
rewrites the ngrok environment and an active ngrok service requires restart.
The wizard never reads or compares the existing token. `check` applies the same
public-webhook and credential-source rules as `install` without writing files.

Configure Twilio once in the Console, under **A MESSAGE COMES IN**:

```text
Webhook
POST
https://<stable-ngrok-domain>/<sms-path>
```

The wizard prints this exact configured URL but does not mutate or probe the
Twilio account and does not claim that the endpoint is reachable.

## Operation and logs

Installing is deliberately non-actuating. Start only after review:

```sh
sudo systemctl start mira.service
sudo systemctl restart mira.service
sudo systemctl stop mira.service
systemctl status mira.service
journalctl -u mira.service
journalctl -u mira.service -f
systemctl status mira-ngrok.service
journalctl -u mira-ngrok.service -f
sudo systemctl restart mira-ngrok.service
```

systemd owns supervisor output in journald. The runtime continues to own its
per-run records under `data/runs/Rxx/`; no additional daemon log is created.

From a shell as the service user, activate the environment and run
`python console.py`. Use `--agent INSTANCE_ID` if discovery lists more than one
runtime. `status`, `jobs`, and `help` run inside the existing service; `quit`
disconnects the client. Keep routine log inspection in `journalctl`, not the
console. Attach/detach never restarts the service.

Uninstalling an ngrok-enabled deployment stops/disables only its profile-scoped
units and removes the managed unit, YAML, and non-secret state. Both environment files are
preserved unless `--purge-env` is explicit. It never removes the ngrok binary,
domain/account, unrelated `ngrok.service`, global configuration, or Twilio
resources.

## Raspberry Pi acceptance plan

The separate-console implementation has offline coverage; the following Pi and
systemd checks must be performed by an authorized operator on the target:

1. Review the deployed revision/configuration, then start the existing service
   with `sudo systemctl start mira.service`. Check its journal for the local
   listener and note systemd's `MainPID`. Use the configured service user below.
2. In an SSH shell with the venv active, run `python console.py`. Record the
   handshake runtime instance ID. Run `help`, `status`, `jobs`, and `job current`;
   record any ongoing RUN IDs. These checks require no physical motion commands.
3. Use Up/Down, cursor editing, Unicode, resize, bracketed paste, and Ctrl+C on
   an unfinished draft. Confirm the draft is cleared, no command is submitted,
   and the runtime ID/MainPID and Job state remain unchanged.
4. Enter `quit`, attach again, and compare the instance ID, MainPID and existing
   Job/RUN identities. Repeat with EOF and closing the client terminal.
5. With explicitly authorized bounded cognition/manual Job work, note the
   accepted request ID, close the client while it runs, and reconnect. Confirm
   outstanding work is shown, a conflicting command is rejected while busy, and
   `--recover REQUEST_ID` retrieves its result without another episode or mutation.
6. Try a second console while the first is attached; expect rejection. Stop the
   service through systemd; the client must report connection loss and the owned
   endpoint must disappear. Start it again and verify a new instance ID and no
   invented transient old response. Verify persistent Jobs by their normal store
   semantics rather than expecting transient response retention across restart.

These checks do not require changing supervision, installing Jobs, modifying
live configuration, or operating actuators as part of implementation validation.

On the target Pi: install and confirm both units enabled; start both; confirm
Mira reports SMS ready and ngrok is active; send one inbound SMS and confirm
exactly one response. Stop ngrok and confirm Mira stays active, restart ngrok
and retest SMS, then reboot and confirm both return. Finally stop Mira and
confirm its graceful SIGTERM shutdown remains intact.
