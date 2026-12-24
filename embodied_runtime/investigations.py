"""Review-only investigation records. No scheduler or Job store dependency."""

import hashlib
import json
import os
from pathlib import Path
import tempfile


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def review_record(parent, decision, rationale, evidence, proposal=None):
    if decision not in ("propose", "conclude", "escalate", "abandon"):
        raise ValueError("unsupported decision")
    if (decision == "propose") != (proposal is not None):
        raise ValueError("proposal required only for propose")
    if (not isinstance(rationale, str) or not rationale.strip()
            or len(rationale) > 500 or not rationale.isprintable()):
        raise ValueError("expected a short printable rationale")
    key = {name: parent[name] for name in ("agent", "job", "run")}
    record = dict(version=1, review_id=digest(key), parent=parent, decision=decision,
                  rationale=rationale, evidence=evidence, proposal=proposal,
                  review_only=True, grants=[])
    # Snapshot caller-owned nested data, including the objective and its rules.
    return json.loads(_canonical(record))


def preserve(directory, record):
    """Publish one complete record per agent/Job/Run without replacing a prior decision."""
    key = {name: record["parent"][name] for name in ("agent", "job", "run")}
    name = digest(key)
    if record["review_id"] != name or record["review_only"] is not True or record["grants"] != []:
        raise ValueError("review identity mismatch")
    data = _canonical(record) + b"\n"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = directory / f"{name}.json"
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        staged = Path(staging) / "review"
        with staged.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(staged, destination)
        except FileExistsError:
            if destination.is_symlink() or destination.read_bytes() != data:
                raise ValueError("conflicting review for this parent Run") from None
    return destination
