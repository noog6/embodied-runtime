"""Offline MIRA-070 contract exercise. No runtime registration or execution."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import sqlite3
from uuid import uuid4

from embodied_runtime.jobs import JobRunStatus


# Source provenance and normalized observations from the original COG-002 replay.
# The checked-in workspace is deliberately a stand-in, never the original program.
RUN42 = "f4956ef1646cb0c3d1fb03024885f39489bb903dae6804242fccefed5c90c7b5"
STAND_IN = b"# Synthetic inventory source for the offline JOB8 handoff.\n"
OBSERVATION = dict(self_test=0, export=0, preserved=False, csv_header=True, reopen=2)


def encode(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class Grant:
    """Trusted fixture provisioned for a single requesting occurrence."""

    run: int
    task: str
    source: str
    profile: str = "cog"
    job: int = 8
    path: str = "inventory.py"
    origin: str = "JOB8/RUN42"
    evidence_source: str = RUN42
    order: str = "COG-002/rev1"
    suite: str = "inventory-baseline-v1"
    probe: str = "e06712a61a7de676bc47043059a6d3fb98be35b1ed33acf173f7032e158c0d35"
    image: str = "1aa6f25f1b9e3956c73e545a3d8077d93cde4396a8455a7fb29e46842bd3ca13"


class RecordedFactory:
    """Separate trusted fixture store. Only the caller-facing copy can be lost or forged."""

    def __init__(self, db: sqlite3.Connection, grant: Grant):
        self.db = db
        self.grant = grant
        db.execute("CREATE TABLE IF NOT EXISTS accepted (attempt TEXT PRIMARY KEY, "
                   "request TEXT UNIQUE, snapshot BLOB, receipt TEXT)")

    def submit(self, attempt, request, snapshot):
        if (request != encode(asdict(self.grant)) or digest(snapshot) != self.grant.source
                or self.grant.source not in (RUN42, digest(STAND_IN))):
            raise ValueError("factory refused request")
        receipt = encode(dict(attempt=attempt, request=digest(request.encode()),
                              fixture="baseline-001", checks=OBSERVATION, cleanup=True))
        with self.db:
            self.db.execute("INSERT INTO accepted VALUES (?,?,?,?)",
                            (attempt, request, snapshot, receipt))

    @classmethod
    def reopen(cls, db):
        rows = db.execute("SELECT request, snapshot FROM accepted LIMIT 2").fetchall()
        if len(rows) != 1:
            raise LookupError("missing or ambiguous acceptance")
        request, snapshot = rows[0]
        grant = Grant(**json.loads(request))
        if grant.source != digest(snapshot):
            raise ValueError("factory snapshot mismatch")
        return cls(db, grant)

    def lookup(self, attempt):
        row = self.db.execute("SELECT receipt FROM accepted WHERE attempt=?", (attempt,)).fetchone()
        return None if row is None else row[0]


class Handoff:
    """Simulate one authorized operation in a private test database."""

    def __init__(self, app, db, factory, grant):
        self.app, self.db, self.factory, self.grant = app, db, factory, grant
        db.execute("CREATE TABLE IF NOT EXISTS requests (request TEXT PRIMARY KEY, "
                   "attempt TEXT UNIQUE, receipt TEXT)")

    @classmethod
    def reopen(cls, app, db, factory):
        # This fixture has exactly one authorized order. Recover its provenance
        # from durable data, without giving a new occurrence submission rights.
        rows = db.execute("SELECT request FROM requests LIMIT 2").fetchall()
        if len(rows) != 1:
            raise LookupError("missing or ambiguous request")
        grant = Grant(**json.loads(rows[0][0]))
        if grant != factory.grant:
            raise ValueError("unrecognized request")
        return cls(app, db, factory, grant)

    def _check(self, binding):
        current, _, _ = self.app._current_job_workspace_authority(binding, binding[2])
        if (self.app.profile.identifier, current.job.id) != (self.grant.profile, self.grant.job):
            raise PermissionError("wrong owner")
        return current

    def _snapshot(self):
        page = self.app.job_workspaces.read(self.grant.job, self.grant.path)
        data = page.content.encode()
        if (page.truncated or page.offset_chars or len(data) != page.size_bytes
                or digest(data) != page.content_version):
            raise ValueError("incomplete snapshot")
        return data

    def submit(self, expected_version):
        binding = self.app._validate_job_work_preconditions()
        current = self._check(binding)
        if (current.run.id, str(current.task.id)) != (self.grant.run, self.grant.task):
            raise PermissionError("wrong occurrence")
        snapshot = self._snapshot()
        if expected_version != self.grant.source or digest(snapshot) != expected_version:
            raise ValueError("stale revision")
        request = encode(asdict(self.grant))
        attempt = uuid4().hex
        # Commit before crossing the boundary. A retry can only inspect this ID.
        with self.db:
            fresh = self.db.execute(
                "INSERT INTO requests(request,attempt) VALUES (?,?) ON CONFLICT(request) DO NOTHING",
                (request, attempt)).rowcount
        if fresh:
            self._check(binding)
            self.factory.submit(attempt, request, snapshot)
        self._check(binding)
        return self.inspect()

    def inspect(self):
        binding = self.app._validate_job_work_preconditions()
        current = self._check(binding)
        request = encode(asdict(self.grant))
        row = self.db.execute("SELECT attempt, receipt FROM requests WHERE request=?",
                              (request,)).fetchone()
        if row is None:
            raise LookupError("unknown request")
        attempt, saved = row
        receipt = saved if saved is not None else self.factory.lookup(attempt)
        self._check(binding)
        if receipt is None:
            raise LookupError("unresolved attempt")
        # Offline oracle for this single recorded case. Exact canonical comparison
        # rejects changed fields, extra claims and JSON boolean/integer confusion.
        expected = dict(attempt=attempt, request=digest(request.encode()),
                        fixture="baseline-001", checks=dict(self_test=0, export=0, preserved=False,
                                                           csv_header=True, reopen=2), cleanup=True)
        if receipt != encode(expected):
            raise ValueError("unverified fixture")
        if saved is None:
            with self.db:
                self.db.execute("UPDATE requests SET receipt=? WHERE attempt=? AND receipt IS NULL",
                                (receipt, attempt))
        if digest(self._snapshot()) != self.grant.source:
            raise ValueError("historical evidence only: stale revision")
        historical = (current.run.id, str(current.task.id)) != (self.grant.run, self.grant.task)
        verified = json.loads(receipt)
        checks = verified["checks"]
        return dict(verified, historical=historical, requester=self.grant.run,
                    suite=self.grant.suite, image=self.grant.image, probe=self.grant.probe,
                    order=self.grant.order, owner=self.grant.job, origin=self.grant.origin, revision=self.grant.source,
                    observation_source=self.grant.evidence_source,
                    finding=(f"Recorded self-test returned {checks['self_test']}. "
                             f"Export returned {checks['export']} and replaced the database with CSV. "
                             f"Reopen returned {checks['reopen']}. Release blocked."),
                    live_execution=False)

    def retain_review(self):
        """Complete only the offline review, never an interrupted run or product release."""
        receipt = self.inspect()
        if receipt["historical"]:
            raise PermissionError("historical evidence cannot finish the new occurrence")
        self.app.finish_job_run(JobRunStatus.COMPLETED, "Offline review completed",
                                result_report=encode(receipt))
