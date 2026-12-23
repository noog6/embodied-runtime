# Agent deployment

The manager runs on a local POSIX host with Python 3.13+, directory locks and
atomic symlink replacement. Use a private instance directory outside both
repositories. A definition package is trusted input. Inspect the files and
pin the revisions you deploy. Keep credentials in the [host environment](secrets.md).

## Try a fresh example

From an [installed checkout](startup.md#quick-start), use the virtual
[Mira package](../agents/mira/) or point PACKAGE at another repository's
agent directory. Managed launches use the published definition’s own instruction files.

```sh
PACKAGE=agents/mira
INSTANCE="$HOME/agents/mira-demo"
python -m embodied_runtime.agent validate "$PACKAGE"
python -m embodied_runtime.agent init "$INSTANCE" "$PACKAGE"
python -m embodied_runtime.agent status "$INSTANCE"
python -m embodied_runtime.agent run "$INSTANCE"
```

The example uses virtual hardware and no model. Stop the foreground process
before updates. The [Startup Wizard](startup.md#external-profiles-and-managed-instances)
accepts `--agent-instance "$INSTANCE"` for systemd deployments. The manager's
`run --service` selects run mode and disables colour. Add `--sms` to opt in
to SMS using the instance settings and host credentials.
For a host without Unix socket support, use `run "$INSTANCE" --no-local-console`
with a run-mode configuration. Use the standard console client for ordinary
deployments. See [startup](startup.md) for service and console behavior.

### Trying Mira's instructions

The package includes Mira's [charter](../agents/mira/charter.md) and
[operating principles](../agents/mira/operating_principles.md). Updating the
checkout alone leaves an existing installation unchanged. The example enables
no model, camera, recurring observations or automatic messaging.

For an interactive check with a configured text provider, use a separate
instance and review the effective configuration before launch. Ask Mira what
she sees without a camera, how she would handle an unexpectedly dark view,
and what she would verify after a change of body. Look for a clear distinction
between present evidence, prior experience and a proposed next check.

## Updating a separate agent

For example, clone the two projects side by side. From embodied-runtime, use
`PACKAGE=../ReFactory/chief_of_staff/cog` and `INSTANCE="$HOME/agents/cog"`
with the fresh installation commands above. After reviewing changes in Git,
stop the instance after active work finishes and inspect the diff. For changes
that leave runtime settings unchanged, the ordinary sequence is

```sh
python -m embodied_runtime.agent diff "$INSTANCE" "$PACKAGE"
python -m embodied_runtime.agent update "$INSTANCE" "$PACKAGE"
python -m embodied_runtime.agent run "$INSTANCE"
```

- Validate builds a temporary installation without starting services or models.
  Init refuses any existing instance path. Status reports the published version.
- Diff stages a complete candidate and lists changed filenames and record actions.
  Use Git or a text diff to review actual content. Update recomputes the plan.
  Keep the source at the reviewed revision between commands. Changes to authority
  or capabilities require `--approve-policy` on update. Review initial policy before init.
- Run holds an exclusive instance lock. Diff and update require the same lock.
  Never point another process directly at managed databases. The lock cannot
  prevent independent writers. Stop external writers before copying state.
- Each update compares package hashes against the last source and the active
  definition. Local-only file changes survive. Competing edits to the same file
  block the update. Resolve manually in a reviewed package and align the active
  definition before retrying. Run refuses changed definitions until reconciled.
  For runtime settings use the reviewed file workflow below.
  Database destinations are always overridden by the manager.
- Versions live at `v1/`, `v2/`, etc. Each has `definition/`, generated
  `profiles/`, private `data/` and `deployment.json`. The manifest tracks UTC
  publication metadata, detected Git revisions, source and deployed SHA-256 hashes
  and stable record mappings. Revisions are informational. Run uses the invoking
  runtime checkout, so keep that checkout or its virtual environment pinned.
- Allow space for a full state copy even for diff. The manager uses SQLite backup
  for databases and copies other offline state including Job workspaces and logs.
  It switches `current` only after staging succeeds. Unchanged updates publish
  nothing. Old versions remain as private snapshots. If publication is interrupted,
  inspect any orphan version before moving it aside. Keep independent backups.
  Switching to an old snapshot loses later state. To undo a definition change
  while preserving newer data, review and deploy the earlier package as an update.
  There is no automatic rollback, snapshot pruning or live reload.

### Preserve host settings during an update

A source package may contain an inactive template. Even when the active
definition matches the previous package byte for byte, replacing that file
can disable cognition. If a package would change runtime settings, `diff`
lists changed TOML keys and shows the staged backend and SMS, initiative
and automatic continuation flags. These are offline checks in the invoking
environment. Launch options such as `--sms` and the service environment can
affect the running configuration.

`update` refuses such a replacement until you select a complete reviewed
file with `--runtime-config FILE`. Comments and formatting alone need no
selection. If local and upstream edits conflict, resolve them with the same
option. For example, work on a private copy outside the version directories:

```sh
REVIEW=$(mktemp)
cp "$INSTANCE/current/definition/runtime.toml" "$REVIEW"
# Compare with the new template locally and apply only intended changes.
"${EDITOR:-vi}" "$REVIEW"
python -m embodied_runtime.agent diff "$INSTANCE" "$PACKAGE" --runtime-config "$REVIEW"
python -m embodied_runtime.agent update "$INSTANCE" "$PACKAGE" --runtime-config "$REVIEW"
```

Keep the reviewed inputs fixed between commands. To accept all package
settings explicitly, select `"$PACKAGE/runtime.toml"`. To retain all local
settings, select `"$INSTANCE/current/definition/runtime.toml"`. The manager
records the package hash separately from the selected file's deployed hash.
Later unrelated package changes retain that selection. Other file conflicts,
policy approval and configuration validation still apply. Remove the private
copy after verification. Keep secrets in the service environment.

### Check the new launch

Start the managed service normally. For systemd, inspect just the current
invocation (substitute the installed unit name):

```sh
UNIT=cog.service
ID=$(systemctl show "$UNIT" -p InvocationID --value)
test -n "$ID" && sudo journalctl "_SYSTEMD_INVOCATION_ID=$ID" --no-pager -o cat |
  grep -E '\[CONFIG\]|\[COGNITION\].*preparation=|\[SMS\].*status=ready|\[APP\] running'
```

Verify the expected version path, profile, backend and model. Require
`preparation=ready` for configured cognition and a ready SMS listener when
expected. A running service can have degraded cognition. Check readiness
before assigning work. Listener readiness alone cannot confirm delivery.

## Definition format

Required files are `profile.toml` with the standard profile table and
`runtime.toml` with matching runtime profile ID. See [configuration](configuration.md).
Optional `charter.md` and `operating_principles.md` supply trusted operator
instructions. `authority.toml` and `capabilities.toml` are tracked metadata only.
No tool registrations, authorization enforcement or credentials come from these
files. Provide external enforcement before enabling privileged work.

Optional `bootstrap/` folders contain one TOML record per file. Keys use
lowercase letters, digits, underscores and hyphens. Enable the corresponding
store in runtime.toml. Review activation flags before applying new definitions.

| Folder | Fields and update semantics |
| --- | --- |
| jobs | Stable `id`, `purpose`, optional `name`, `enabled` (default false), `procedure` ID and `requires` string list. Reconcile name, purpose and enabled individually. Requirements describe the procedure and cannot grant tools. |
| memories | `id`, `summary`, optional `source`. Seed a fact linked to the agent once. Later changes retain the original record. |
| procedures | `id` and nonempty string array `steps`. A referencing Job opts into procedure policy. Revisions become pending suggestions. Review or reject the outstanding proposal first. Use the [procedure workflow](job-procedures.md) for activation. |
| schedules | One per `job` ID. Choose `trigger` (e.g. runtime_ready), daily `local_time` (HH:MM), or hourly `minute`. Optional clock `timezone` defaults to UTC. `enabled` defaults to false. A trigger kind change requires manual migration. |

Removing bootstrap files retires the seed while preserving installed records,
including enabled schedules. Explicitly disable work before retirement. Keep IDs
stable. A renamed ID denotes a different seed. Changes to a Job's definition
or schedule may require renewed procedure review. A conflict or invalid record
discards the staged copy and leaves the active version in place.

## Launch evidence

Where [capability discovery](jobs.md#capability-discovery) is already offered,
request `{"name":"deployment"}`. The CLI captures startup metadata once.
Managed runs use the same validated manifest for their arguments and definition
version, package revision and runtime revision at deployment. A later runtime
upgrade can leave that historical revision unchanged. Direct launches omit
managed provenance. The charter and operating-principles SHA-256 values identify
the file bytes loaded into startup instructions before decoding and trimming.
They cannot establish whether the agent followed those instructions.

The separate checkout HEAD is best effort. Git runs locally with a two-second
timeout only for an apparent checkout containing the imported module, with
the top level checked and inherited Git overrides removed. Missing Git,
an installed wheel, a timeout or an untrusted checkout can leave this value
unknown. HEAD does not certify clean files. No Git command or document read
is performed by a catalog request. The result excludes launch arguments,
file paths, raw policy text, secrets, route names and manifest records.
