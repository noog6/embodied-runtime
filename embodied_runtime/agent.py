"""Offline, versioned agent deployment for a local POSIX host."""

import argparse
from contextlib import contextmanager, closing
from datetime import UTC, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import tomllib

from . import cli
from .bootstrap import reconcile
from .profile import load_profile

_FILES = ("runtime.toml", "profile.toml", "charter.md", "operating_principles.md",
          "authority.toml", "capabilities.toml")


def _revision(path):
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "--verify", "HEAD"],
                                capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _read_file(path):
    if path.is_symlink():
        raise ValueError(f"linked definition: {path}")
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"expected regular definition file up to 1 MiB: {path}")
    content = path.read_bytes()
    if path.suffix == ".toml":
        tomllib.loads(content.decode("utf-8"))
    return content


def _files(root):
    files = {}
    paths = [root / name for name in _FILES]
    bootstrap = root / "bootstrap"
    if bootstrap.is_symlink():
        raise ValueError("linked bootstrap directory")
    if bootstrap.exists():
        for folder in bootstrap.iterdir():
            if (folder.is_symlink() or not folder.is_dir()
                    or folder.name not in ("jobs", "memories", "procedures", "schedules")):
                raise ValueError(f"invalid bootstrap directory: {folder}")
            paths.extend(folder.glob("*.toml"))
    for path in paths:
        if not path.exists() and not path.is_symlink():
            continue
        content = _read_file(path)
        files[path.relative_to(root).as_posix()] = content
    if not {"profile.toml", "runtime.toml"} <= files.keys():
        raise ValueError("profile.toml and runtime.toml required")
    return files


def _hashes(files):
    return {key: hashlib.sha256(value).hexdigest() for key, value in files.items()}


def _runtime_fields(content):
    """Compare TOML leaves without printing values or treating comments as changes."""
    def leaves(table, prefix):
        for key, value in table.items():
            path = (*prefix, key)
            if isinstance(value, dict) and value:
                yield from leaves(value, path)
            else:
                yield path, repr(value)

    return dict(leaves(tomllib.loads(content.decode("utf-8")), ()))


def _merge_files(base, live, package, changes, runtime_config=None):
    result = dict(live)
    current, desired = _hashes(live), _hashes(package)
    for key in sorted(base.keys() | package.keys() | live.keys()):
        old, local, new = base.get(key), current.get(key), desired.get(key)
        if key == "runtime.toml" and runtime_config is not None:
            result[key] = _read_file(runtime_config)
            changes.append("use reviewed runtime.toml")
        elif new == old:
            if local != old:
                changes.append(f"retain local {key}")
        elif new == local:
            changes.append(f"adopt matching {key}")
        elif local != old:
            hint = " (resolve with --runtime-config FILE)" if key == "runtime.toml" else ""
            raise ValueError(f"conflict: local and package edits to {key}{hint}")
        elif new is None:
            if not key.startswith("bootstrap/"):
                raise ValueError(f"refusing removal of {key}")
            changes.append(f"retire {key}, preserve installed records")
            del result[key]
        else:
            result[key] = package[key]
            changes.append(f"{'add' if old is None else 'update'} {key}")
    return result


def _arguments(version):
    definition = version / "definition"
    args = ["--config", str(definition / "runtime.toml"),
            "--profiles-directory", str(version / "profiles"),
            "--state-directory", str(version / "data")]
    for option, name in (("--charter", "charter.md"),
                         ("--operating-principles", "operating_principles.md")):
        path = definition / name
        if path.exists():
            args.extend((option, str(path)))
    return args


def _copy_state(source, target):
    # The instance lock excludes managed launches. Keep SQLite sidecars out
    # of the copy and capture committed WAL pages via the backup API.
    for path in source.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"unexpected state entry: {path}")
    for path in source.iterdir():
        out = target / path.name
        if path.is_dir():
            shutil.copytree(path, out)
        elif path.suffix == ".sqlite3":
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, \
                    closing(sqlite3.connect(out)) as dst:
                src.backup(dst)
        elif not path.name.endswith((".sqlite3-wal", ".sqlite3-shm", ".sqlite3-journal")):
            shutil.copy2(path, out)


@contextmanager
def _lock(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _active(root):
    target = os.readlink(root / "current")
    if not re.fullmatch(r"v[0-9]+", target):
        raise ValueError("invalid current version")
    version = root / target
    if version.is_symlink() or (version / "data").is_symlink() or (version / "definition").is_symlink():
        raise ValueError("invalid deployment layout")
    info = json.loads((version / "deployment.json").read_text(encoding="utf-8"))
    if info["format"] != 1 or info["version"] != int(target[1:]):
        raise ValueError("incompatible deployment metadata")
    return version, info


def _prepare(stage, source, active, old, *, runtime_config=None, preview=False):
    package = _files(source)
    changes = []
    live = _files(active / "definition") if active else {}
    merged = _merge_files(old.get("source", {}), live, package, changes, runtime_config)
    runtime_changed = active is not None and merged["runtime.toml"] != live["runtime.toml"]
    if runtime_changed:
        before = _runtime_fields(live["runtime.toml"])
        after = _runtime_fields(merged["runtime.toml"])
        fields = [json.dumps(".".join(k)) for k in sorted(before.keys() | after.keys())
                  if before.get(k) != after.get(k)]
        if fields:
            print("Changed runtime settings:", ", ".join(fields))
            if runtime_config is None:
                message = "Review runtime changes and pass --runtime-config FILE to update"
                if not preview:
                    raise ValueError(message)
                print(message)
    definition = stage / "definition"
    for key, content in merged.items():
        path = definition / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    _, args, _ = cli.parse_launch_arguments(_arguments(stage))
    cli.validate_launch_dependencies(args)
    if runtime_changed or runtime_config is not None:
        print(f"Staged defaults: cognition={args.cognition} sms={args.sms_enabled} "
              f"initiative={args.initiative} auto_continue={args.jobs_auto_continue}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.profile):
        raise ValueError("invalid profile identifier")
    if active and args.profile != old["profile"]:
        raise ValueError("cannot change instance identity")
    (stage / "profiles").mkdir()
    (stage / "profiles" / f"{args.profile}.toml").write_bytes(merged["profile.toml"])
    profile = load_profile(args.profile, stage / "profiles")
    data = stage / "data"
    data.mkdir()
    if active:
        for category in ("jobs", "memories"):
            db = "jobs.sqlite3" if category == "jobs" else "memory.sqlite3"
            if old["records"][category] and not (active / "data" / db).is_file():
                raise ValueError(f"missing managed database: {db}")
        _copy_state(active / "data", data)
    records = old.get("records", {k: {} for k in ("jobs", "memories", "summaries",
                                                   "procedures", "schedules")})
    reconcile(definition / "bootstrap", data, profile, args, records, changes)
    manifest = dict(format=1, profile=profile.identifier, version=old.get("version", 0) + 1,
                    created=datetime.now(UTC).isoformat(), records=records,
                    source=_hashes(package), deployed=_hashes(merged),
                    package_revision=_revision(source), runtime_revision=_revision(Path(__file__).parent))
    (stage / "deployment.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    for change in changes:
        print(change)
    return manifest


def instance_arguments(root: Path, *, service=False, sms=False) -> list[str]:
    """Inspect the published launch. The manager holds the lock for actual runs."""
    return _instance_launch(root, service=service, sms=sms)[0]


def _instance_launch(root, *, service, sms):
    """Use the same validated deployment for launch arguments and provenance."""
    if root.is_symlink():
        raise ValueError("use a real instance directory")
    active, old = _active(root.resolve(strict=True))
    if _hashes(_files(active / "definition")) != old["deployed"]:
        raise ValueError("unreviewed local edits: diff and update first")
    profile = load_profile(old["profile"], active / "profiles")
    if (active / "profiles" / f"{profile.identifier}.toml").read_bytes() != (
            active / "definition/profile.toml").read_bytes():
        raise ValueError("staged profile mismatch")
    argv = _arguments(active)
    if service:
        argv.extend(("--mode", "run", "--no-color"))
    if sms:
        argv.append("--sms")
    return argv, {key: old.get(key) for key in ("version", "package_revision", "runtime_revision")}


def deploy(command, root, source, approve_policy=False, no_local_console=False,
           *, service=False, sms=False, runtime_config=None):
    if root.is_symlink():
        raise ValueError("use a real instance directory")
    root = root.resolve()
    if source:
        source = source.resolve(strict=True)
        if source == root or root in source.parents or source in root.parents:
            raise ValueError("keep package and instance separate")
    if command == "init":
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        try:
            return _operate(command, root, source, approve_policy, no_local_console)
        except BaseException:
            # Only remove the empty directory we just created.
            if not any(root.iterdir()):
                root.rmdir()
            raise
    return _operate(command, root, source, approve_policy, no_local_console, service=service,
                    sms=sms, runtime_config=runtime_config)


def _operate(command, root, source, approve_policy, no_local_console, *,
             service=False, sms=False, runtime_config=None):
    if command == "status":
        _, old = _active(root)
        print(json.dumps({k: old[k] for k in ("profile", "version", "created",
                                              "package_revision", "runtime_revision")}))
        return 0
    with _lock(root):
        if command == "run":
            argv, deployment = _instance_launch(root, service=service, sms=sms)
            if no_local_console:
                argv.append("--no-local-console")
            return cli.main(argv, deployment=deployment)
        active, old = (None, {}) if command == "init" else _active(root)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            candidate = Path(tmp) / "candidate"
            candidate.mkdir(mode=0o700)
            info = _prepare(candidate, source, active, old, runtime_config=runtime_config,
                            preview=command == "diff")
            if info["source"] == old.get("source") and info["deployed"] == old.get("deployed"):
                print("No definition changes")
                return 0
            if command == "diff":
                return 0
            if active and not approve_policy and any(
                old["deployed"].get(k) != info["deployed"].get(k)
                for k in ("authority.toml", "capabilities.toml")
            ):
                raise ValueError("review policy changes and pass --approve-policy")
            destination = root / f"v{info['version']}"
            if destination.exists() or destination.is_symlink():
                raise ValueError("unpublished version exists, inspect before retrying")
            link = Path(tmp) / "current"
            link.symlink_to(destination.name)
            candidate.rename(destination)
            link.replace(root / "current")
            print(f"Published {destination.name}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("init", "diff", "update", "validate", "status", "run"):
        sub = commands.add_parser(action)
        if action != "validate":
            sub.add_argument("instance", type=Path)
        if action not in ("status", "run"):
            sub.add_argument("package", type=Path)
        if action == "run":
            sub.add_argument("--service", action="store_true", help="run headless without colour")
            sub.add_argument("--sms", action="store_true", help="enable configured SMS transport")
            sub.add_argument("--no-local-console", action="store_true")
        if action in ("diff", "update"):
            sub.add_argument("--runtime-config", type=Path, metavar="FILE",
                             help="select the complete reviewed runtime TOML for this deployment")
        if action == "update":
            sub.add_argument("--approve-policy", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            with tempfile.TemporaryDirectory() as tmp:
                _prepare(Path(tmp), args.package.resolve(strict=True), None, {})
            return 0
        return deploy(args.command, args.instance, getattr(args, "package", None),
                      getattr(args, "approve_policy", False), getattr(args, "no_local_console", False),
                      service=getattr(args, "service", False), sms=getattr(args, "sms", False),
                      runtime_config=getattr(args, "runtime_config", None))
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
