"""Offline operator archive. Stop every writer before moving any artifacts."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path

from .jobs.workspace import FilesystemJobWorkspaceStore, WorkspaceError, workspace_root_for_database


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("archive", "restore"))
    parser.add_argument("database", type=Path)
    parser.add_argument("job", help="JOB number, e.g. 16", type=int)
    parser.add_argument("path", help="exact root text file name")
    parser.add_argument("version", help="expected content_version from job files")
    parser.add_argument("--apply", action="store_true", help="move after stopping the runtime")
    args = parser.parse_args(argv)
    if not args.database.is_file() or args.database.is_symlink():
        parser.error("use the actual Jobs database path")
    active = workspace_root_for_database(args.database.resolve())
    archive = active.with_name(active.name + "-archive")
    src, dst = (active, archive) if args.operation == "archive" else (archive, active)
    if not src.is_dir() or not active.is_dir() or args.job <= 0 or "/" in args.path:
        parser.error("check source root, positive Job number and root file name")
    try:
        with closing(FilesystemJobWorkspaceStore(src)) as source:
            snapshot = source.read(args.job, args.path)
            if snapshot.content_version != args.version:
                parser.error("stale source version")
            if args.apply:
                with closing(FilesystemJobWorkspaceStore(dst)) as destination:
                    # Persist the destination root before removing a source entry.
                    fd = os.open(dst.parent, os.O_DIRECTORY | os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                    source.transfer_offline(destination, args.job, args.path, args.version)
            print(json.dumps(dict(status="verified_move" if args.apply else "source_verified_only",
                                  operation=args.operation, job=args.job, path=args.path,
                                  content_version=snapshot.content_version)))
    except (WorkspaceError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
