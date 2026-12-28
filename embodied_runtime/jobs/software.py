"""Operator-scoped ReFactory v1. Only the preserved Cog inventory replay."""
import asyncio
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys
import time
from uuid import UUID

from . import assignments
from .model import JobRunStatus

CONTROL = Path("/run/refactory")
SOURCE = "f4956ef1646cb0c3d1fb03024885f39489bb903dae6804242fccefed5c90c7b5"
PROBE = "e06712a61a7de676bc47043059a6d3fb98be35b1ed33acf173f7032e158c0d35"
IMAGE = "1aa6f25f1b9e3956c73e545a3d8077d93cde4396a8455a7fb29e46842bd3ca13"
WORKER = "5e915458f556a92401773d13776de6fa61311f7ddfd5e9bbfed470c4e169c099"
CHECKS = dict(self_test=0, export=0, preserved=False, csv_header=True, reopen=2)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require(condition):
    if not condition:
        raise ValueError("software replay evidence or authority unavailable")


def selected(profile, context, invocation):
    binding = context.binding
    return (sys.platform == "linux" and profile == "cog" and binding.job.id == 8
            and invocation == context.cost_origin == "manual"
            and not context.simulation_authorized and not context.assignment
            and not binding.job.procedure_experiment
            and (CONTROL / f"{binding.task.id}.json").exists())


def load(current):
    reader = dict(run=current.run.id, task=str(current.task.id))
    path = CONTROL / (reader["task"] + ".json")
    for item, kind in ((CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 2048)
    raw = path.read_bytes().strip()
    data = json.loads(raw)
    owner = data["owner"]
    require(set(owner) == {"run", "task"} and type(owner["run"]) is int
            and 42 < owner["run"] < 2**63 and str(UUID(owner["task"])) == owner["task"])
    expires = data["expires"]
    require(type(expires) is int and 0 < expires - time.time() <= 900)
    expected = dict(contract="cog-job8-run42-v1", owner=owner, reader=reader,
                    action="submit" if owner == reader else "inspect", expires=expires,
                    source=SOURCE, image=IMAGE, worker=WORKER, probe=PROBE)
    require(raw == canonical(expected))
    return expected


def verify_source(app, binding):
    current, _, _ = app._current_job_workspace_authority(binding, binding[2])
    require(current.job.enabled and current.job.id == 8 and str(current.job.target) == "agent:cog"
            and app.jobs.get_job(8) == current.job)
    origin = app.jobs.get_run(42)
    require(origin and origin.job_id == 8 and origin.status == JobRunStatus.COMPLETED)
    page = app.job_workspaces.read(8, "inventory.py")
    data = page.content.encode()
    require(not page.truncated and page.offset_chars == 0 and len(data) == page.size_bytes
            and page.content_version == sha256(data).hexdigest() == SOURCE)


def authenticate(sock):
    import pwd
    _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require(uid == pwd.getpwnam("refactory-worker").pw_uid != 0
            and os.geteuid() == pwd.getpwnam("cog").pw_uid != uid)


async def exchange(grant, check):
    path = CONTROL / "worker" / (grant["reader"]["task"] + ".sock")
    async with asyncio.timeout(65):
        reader, writer = await asyncio.open_unix_connection(str(path), limit=4096)
        try:
            authenticate(writer.get_extra_info("socket"))
            check()
            writer.write(sha256(canonical(grant)).hexdigest().encode())
            await writer.drain()
            return await reader.readuntil(b"\n")
        finally:
            # Disconnect signals cancellation to a still-running foreground controller.
            writer.close()


def verified(raw, grant, admission):
    packet = json.loads(raw)
    result = packet["result"]
    owner = grant["owner"]
    require(re.fullmatch("[0-9a-f]{64}", result["request"]))
    expected = dict(owner=owner, admission=admission, attempt="job8-" + UUID(owner["task"]).hex,
                    request=result["request"], source=SOURCE, suite=PROBE, image=IMAGE,
                    worker=WORKER, cleanup=True, status=result["status"])
    require(result["status"] in ("defect_reproduced", "deadline", "cancelled", "output_limit",
                                 "infrastructure_error", "interrupted"))
    if result["status"] != "interrupted":
        wall = result["wall_s"]
        require(type(wall) in (float, int) and math.isfinite(wall) and 0 <= wall <= 60)
        expected.update(wall_s=wall)
    if result["status"] == "defect_reproduced":
        cpu = result["reported_child_cpu_s"]
        require(type(cpu) in (float, int) and math.isfinite(cpu) and 0 <= cpu <= 25)
        expected.update(checks=CHECKS, reported_child_cpu_s=cpu)
    token = sha256(canonical(grant)).hexdigest()
    require(raw == canonical(dict(grant=token, result=expected)) + b"\n")
    return expected


async def review(app, binding):
    current = binding[0]
    grant = load(current)
    action = grant["action"]
    owner = grant["owner"]

    def check():
        verify_source(app, binding)
        require(load(current) == grant)

    check()
    if action == "submit":
        choice, value = await assignments.decision(
            app._cognition_backend,
            "Operator permits one synthetic ReFactory replay of JOB8/RUN42 inventory.py. "
            "Compare self-test with exporting CSV onto a disposable database and reopening. "
            "No edits, real data, deployment or additional work.",
            'Choose {"submit":"inventory-baseline-v1"} or {"decline":"reason"}.',
            {"submit": 64, "decline": 300})
        if choice == "decline":
            return False, "Replay declined", value
        require(value == "inventory-baseline-v1")
    check()
    attempt = "job8-" + UUID(owner["task"]).hex
    request = canonical(owner).decode()
    admission = app.jobs.reserve_inventory_replay(
        attempt, request, grant=canonical(grant).decode() if action == "submit" else None)
    raw = await exchange(grant, check)
    result = verified(raw, grant, sha256(admission.encode()).hexdigest())
    app.jobs.record_inventory_receipt(attempt, request, canonical(result).decode())
    check()
    facts = canonical(dict(origin="JOB8/RUN42", historical=action == "inspect",
                           result=result)).decode()
    if result["status"] != "defect_reproduced":
        return False, "No verified inventory verdict", facts
    summary = "Recorded export data loss. Release blocked."
    try:
        kind, text = await assignments.decision(
            app._cognition_backend, facts,
            'Review the ReFactory evidence for the operator. Return {"report":"assessment"} or '
            '{"decline":"reason"}. Explain the self-test, export, database preservation, '
            'reopen and release implications. No edits or actions. Treat history as history.',
            {"report": 1200, "decline": 300})
    except Exception:
        kind, text = "decline", "Assessment unavailable"
    check()
    report = f"{summary}\n{facts}\nCog ({kind}): {text}"
    return kind == "report", summary, report
