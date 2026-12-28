"""Manual JOB8 revision admission. No scheduler, provider calls or tool registration."""
import asyncio
from contextlib import contextmanager, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from uuid import UUID

from . import inventory_feedback, inventory_revision, software

CONTROL = software.CONTROL
ORDER = "cog-002-job8-v1"
MAX_MICRO_USD = 250_000


def require(ok):
    if not ok:
        raise ValueError("Inventory admission unavailable")


def load(current):
    number, task = current.run.id, str(current.task.id)
    require(type(number) is int and 45 < number < 2**63 and str(UUID(task)) == task)
    path = CONTROL / ("revision-" + task + ".json")
    for item, kind in ((CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 2048)
    raw = path.read_bytes().removesuffix(b"\n")
    data = json.loads(raw)
    source, bundle, slot, expires = (data[k] for k in ("source", "bundle", "slot", "expires"))
    require(type(slot) is int and 1 <= slot <= 3 and type(expires) is int
            and 0 < expires - time.time() <= 900 and source != software.SOURCE
            and all(re.fullmatch("[a-f0-9]{64}", h) for h in (source, bundle)))
    grant = dict(contract="inventory-admission-v1", assignment=ORDER,
                 owner=dict(run=number, task=task), source=source, slot=slot,
                 expires=expires, image=software.IMAGE, bundle=bundle,
                 suite="inventory-export-v2", attempts=3, total_seconds=90, cognition_micro_usd=0)
    require(raw == software.canonical(grant))
    return grant


@contextmanager
def transaction(root: Path):
    """One dedicated private state directory per instance, outside all workspaces."""
    info = root.lstat()
    require(root.resolve() == root and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid() and not info.st_mode & 0o077)
    path = root / (ORDER + ".sqlite")
    require(not path.is_symlink())
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts(
            slot INTEGER PRIMARY KEY CHECK(slot BETWEEN 1 AND 3),
            number INTEGER UNIQUE, task TEXT UNIQUE, source TEXT UNIQUE,
            grant BLOB NOT NULL, submission TEXT UNIQUE, frame BLOB NOT NULL,
            reserved_s INTEGER NOT NULL CHECK(reserved_s=30),
            ack BLOB, receipt BLOB, verdict TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS charges(
            request TEXT PRIMARY KEY, maximum INTEGER NOT NULL, actual INTEGER)""")
        yield db


def _spent(db):
    rows = db.execute("SELECT maximum, actual FROM charges").fetchall()
    require(all(type(actual) is int and 0 <= actual <= maximum for maximum, actual in rows))
    return sum(actual for _, actual in rows)


def reserve_call(root, request, maximum, *, ceiling=MAX_MICRO_USD):
    """Accounting gate only. A trusted caller must separately authorize and enforce
    a provider-side upper bound, rounded up to integer micro-USD including retries.
    Never pass an estimate or a model-supplied maximum. No provider is wired here.
    """
    require(str(UUID(request)) == request and type(maximum) is int and maximum > 0)
    with transaction(root) as db:
        require(type(ceiling) is int and _spent(db) + maximum <= ceiling <= MAX_MICRO_USD)
        db.execute("INSERT INTO charges VALUES (?,?,NULL)", (request, maximum))


def record_call(root, request, actual):
    """Missing or over-bound usage leaves the reservation blocking future work."""
    require(type(actual) is int and 0 <= actual <= MAX_MICRO_USD)
    with transaction(root) as db:
        changed = db.execute("""UPDATE charges SET actual=?
            WHERE request=? AND actual IS NULL AND maximum>=?""", (actual, request, actual))
        require(changed.rowcount == 1)


def reserve(root, grant, frame):
    owner = grant["owner"]
    with transaction(root) as db:
        require(_spent(db) <= MAX_MICRO_USD)
        rows = db.execute("SELECT number,grant,verdict FROM attempts ORDER BY slot").fetchall()
        require(len(rows) + 1 == grant["slot"] and 30 * grant["slot"] <= 90)
        for number, raw, verdict in rows:
            require(number < owner["run"] and verdict == "fail"
                    and json.loads(raw)["bundle"] == grant["bundle"])
        db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,30,NULL,NULL,NULL)",
                   (grant["slot"], owner["run"], owner["task"], grant["source"],
                    software.canonical(grant), sha256(frame).hexdigest(), frame))


def acknowledge(root, grant, submission, ack):
    with transaction(root) as db:
        changed = db.execute("""UPDATE attempts SET ack=?
            WHERE grant=? AND submission=? AND ack IS NULL AND receipt IS NULL""",
                             (ack, software.canonical(grant), submission))
        require(changed.rowcount == 1)


def settle(root, grant, submission, ack, raw, verdict):
    with transaction(root) as db:
        changed = db.execute("""UPDATE attempts SET receipt=?,verdict=?
            WHERE grant=? AND submission=? AND ack=? AND receipt IS NULL""",
                             (raw, verdict, software.canonical(grant), submission, ack))
        require(changed.rowcount == 1)


async def submit(app, context, invocation, binding, state_root):
    """Internal foreground adapter. Caller provides captured authority and fixed state root."""
    current = binding[0]
    grant = load(current)
    source = grant["source"]

    def snapshot():
        require(context.binding == current and invocation == context.cost_origin == "manual"
                and not context.simulation_authorized and not context.assignment
                and not current.job.procedure_experiment and load(current) == grant
                and not (CONTROL / (grant["owner"]["task"] + ".json")).exists())
        return inventory_revision.prepare(app, binding, source)

    frame = snapshot()
    submission = sha256(frame).hexdigest()
    owner = grant["owner"]
    path = CONTROL / "worker" / ("revision-" + owner["task"] + ".sock")
    token = sha256(software.canonical(grant)).hexdigest().encode()
    async with asyncio.timeout(90):
        reader, writer = await asyncio.open_unix_connection(str(path), limit=4096)
        try:
            software.authenticate(writer.get_extra_info("socket"))
            require(snapshot() == frame)
            reserve(state_root, grant, frame)
            writer.write(token + len(frame).to_bytes(4, "big") + frame)
            await writer.drain()
            ack = await reader.readexactly(160)
            require(ack[:128] == token + submission.encode())
            acknowledge(state_root, grant, submission, ack)
            require(snapshot() == frame)
            writer.write(sha256(b"commit:" + ack).hexdigest().encode())
            await writer.drain()
            require(await reader.readexactly(64) == token)
            request = (await reader.readexactly(64)).decode("ascii")
            raw = await reader.readuntil(b"\n")
            result = inventory_feedback.review(
                raw, number=owner["run"], task=owner["task"], source=source,
                submission=submission, request=request)
            # Persist authenticated history even if the operator revoked authority meanwhile.
            settle(state_root, grant, submission, ack, raw, result["receipt"]["verdict"])
            require(snapshot() == frame)
            return result
        finally:
            writer.close()
