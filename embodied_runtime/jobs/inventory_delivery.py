"""COG-027 manual revision delivery and historical settlement. No model calls."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from uuid import UUID

from . import inventory_admission as admission, inventory_feedback, software
from .inventory_admission import require
from .software import canonical

MAINTENANCE_JOB = "Lab inventory maintenance (restricted)"
STATE = Path("/srv/cog/data/inventory-admission")


def markers(current):
    task = str(current.task.id)
    return [prefix for prefix in ("revision-", "history-", "repair-", "")
            if os.path.lexists(admission.CONTROL / (prefix + task + ".json"))]


def selected(profile, context):
    return (sys.platform == "linux" and profile == "cog" and (
            (context.binding.job.id == 8 and any(markers(context.binding)))
            or (context.binding.job.id > 9 and (
                context.binding.job.name == MAINTENANCE_JOB
                or "repair-" in markers(context.binding)))))


def _history(current):
    task = str(current.task.id)
    require(str(UUID(task)) == task)
    path = admission.CONTROL / ("history-" + task + ".json")
    for item, kind in ((admission.CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 2048)
    raw = path.read_bytes().removesuffix(b"\n")
    data = json.loads(raw)
    slot, expires = data["slot"], data["expires"]
    require(type(slot) is int and 1 <= slot <= 3 and type(expires) is int
            and 0 < expires - time.time() <= 900 and type(data["priorities"]) is dict
            and re.fullmatch("[a-f0-9]{64}", data["evidence"]))
    with admission.transaction(STATE) as db:
        row = db.execute("""SELECT number,task,source,grant,submission,frame
                            FROM attempts WHERE slot=?""", (slot,)).fetchone()
    require(row is not None)
    number, original, source, grant, submission, frame = row
    require(number < current.run.id and original != task and sha256(frame).hexdigest() == submission)
    owner = dict(run=number, task=original)
    expected = dict(contract="inventory-history-v1", assignment=admission.ORDER,
                    reader=dict(run=current.run.id, task=task), slot=slot, owner=owner,
                    source=source, submission=submission, admission=sha256(grant).hexdigest(),
                    expires=expires, evidence=data["evidence"], priorities=data["priorities"])
    require(raw == canonical(expected))
    return expected


def _recover(grant, raw):
    require(len(raw) <= 4096 and sha256(raw).hexdigest() == grant["evidence"])
    packet = json.loads(raw)
    owner = grant["owner"]
    verified = packet["verdict"] in ("pass", "fail")
    priorities = grant["priorities"]
    if verified:
        inventory_feedback.review(raw, number=owner["run"], task=owner["task"],
                                  source=grant["source"], submission=grant["submission"],
                                  request=packet["request"], priorities=priorities)
    else:
        status = packet["status"]
        require(not priorities and status in ("interrupted", "cancelled", "deadline", "output_limit",
                                              "infrastructure_error", "invalid_evidence", "unresolved"))
        expected = dict(status=status, cleanup=None, verdict="unverified")
        if status != "unresolved":
            require(re.fullmatch("[a-f0-9]{64}", packet["request"]))
            expected.update(request=packet["request"], cleanup=True)
        require(canonical(expected) + b"\n" == raw)
    with admission.transaction(STATE) as db:
        row = db.execute("""SELECT grant,ack,receipt,verdict FROM attempts
                            WHERE slot=? AND submission=? AND number=? AND task=? AND source=?""",
                         (grant["slot"], grant["submission"], owner["run"],
                          owner["task"], grant["source"])).fetchone()
        require(row and sha256(row[0]).hexdigest() == grant["admission"])
        _, ack, receipt, verdict = row
        if packet.get("request"):
            require(ack and len(ack) == 160 and ack[:128] ==
                    (grant["admission"] + grant["submission"]).encode())
        if receipt is not None:
            require(receipt == raw and verdict == packet["verdict"])
        elif verified or packet["status"] != "unresolved":
            require(verdict is None)
            db.execute("UPDATE attempts SET receipt=?,verdict=? WHERE slot=?",
                       (raw, packet["verdict"], grant["slot"]))
        db.execute("""CREATE TABLE IF NOT EXISTS inventory_reads(
            reader INTEGER PRIMARY KEY, task TEXT UNIQUE, slot INTEGER,
            permission BLOB, evidence BLOB, recorded INTEGER)""")
        reader = grant["reader"]
        db.execute("INSERT OR IGNORE INTO inventory_reads VALUES(?,?,?,?,?,?)",
                   (reader["run"], reader["task"], grant["slot"], canonical(grant),
                    raw, int(time.time())))
        require(db.execute("SELECT permission,evidence FROM inventory_reads WHERE reader=?",
                           (reader["run"],)).fetchone() == (canonical(grant), raw))
        if not verified:
            return dict(receipt=packet, defects=[])
        # Root-approved changes are scoped to this occurrence. Newer readers win.
        effective = {}
        for permission, in db.execute("""SELECT permission FROM inventory_reads
                WHERE slot=? AND reader<=? ORDER BY reader""", (grant["slot"], reader["run"])):
            effective.update(json.loads(permission)["priorities"])
        return inventory_feedback.review(raw, number=owner["run"], task=owner["task"],
                                         source=grant["source"], submission=grant["submission"],
                                         request=packet["request"], priorities=effective)


async def _read(current, check):
    grant = _history(current)
    token = sha256(canonical(grant)).hexdigest().encode()
    path = admission.CONTROL / "worker" / ("history-" + grant["reader"]["task"] + ".sock")
    async with asyncio.timeout(20):
        reader, writer = await asyncio.open_unix_connection(str(path), limit=4096)
        try:
            software.authenticate(writer.get_extra_info("socket"))
            check()
            require(_history(current) == grant)
            writer.write(token)
            await writer.drain()
            require(await reader.readexactly(64) == token)
            raw = await reader.readuntil(b"\n")
            check()
            require(_history(current) == grant)
            return _recover(grant, raw), grant
        finally:
            writer.close()


def report(view, origin=None, *, repair=False):
    receipt = view["receipt"]
    verdict = receipt["verdict"]
    historical = origin is not None
    scope = "Historical" if historical else "At submission"
    identity = origin if historical else receipt
    owner = identity["owner"]
    summary = f"{scope} JOB8/RUN{owner['run']} inventory-export-v2: {verdict}. "
    summary += "Release blocked." if verdict != "pass" else "No release authorized."
    # Ordinary Job continuity retains only the first 320 summary characters.
    if view["defects"]:
        first = view["defects"][0]
        summary += (f" {len(view['defects'])} failed checks. First {first['priority']} "
                    f"{first['severity']} {first['case']}.")
    summary += f" Source {receipt.get('evidence', identity)['source'][:12]}. See run report."
    lines = [summary, f"Task {owner['task']}", "Source " + (
        identity["source"] if historical else receipt["evidence"]["source"]),
        "Submission " + identity["submission"], "Request " + receipt.get("request", "unknown")]
    if historical:
        lines.append("Original revision only. Current workspace and release readiness not established.")
    if verdict == "unverified":
        lines.append(f"{receipt['status']}, cleanup={receipt['cleanup']}. Stop. Do not resubmit.")
    else:
        e = receipt["evidence"]
        lines.append(f"Developer self-test exit {e['self_test']}. Lifecycle {e['lifecycle']}. "
                     f"Exports {e['export_checks']}. Worker {receipt['wall_s']} s. Cleanup confirmed.")
        for d in view["defects"]:
            lines.append(f"{d['priority']} ({d['priority_source']}) {d['severity']} {d['case']} "
                         f"input={d['input']} expected={d['expected']} "
                         f"observed={canonical(d['observed']).decode()}")
        if not repair:
            lines.append("Stop. Any further repair or test requires authority.")
        if view["defects"] and not repair:
            lines.append("\nNext check: Before proposing a repair, does the workspace still match "
                         "this tested source, and which failure should be addressed first?")
    text = "\n".join(lines)
    require(len(text) <= 8000)
    # A verified negative is successful evidence delivery, never application acceptance.
    return verdict != "unverified", summary, text


async def deliver(app, context, invocation, binding):
    current = binding[0]
    routes = markers(current)

    def check():
        require(routes in (["revision-"], ["history-"]) and markers(current) == routes
                and invocation == context.cost_origin == "manual" and context.binding is current
                and not context.assignment and not context.simulation_authorized
                and not current.job.procedure_experiment and app.profile.identifier == "cog"
                and current.job.id == current.run.job_id == 8 and current.job.enabled
                and str(current.job.target) == "agent:cog" and app.jobs.get_job(8) == current.job)
        app._current_job_workspace_authority(binding, binding[2])

    check()
    if routes == ["history-"]:
        view, origin = await _read(current, check)
    else:
        view = await admission.submit(app, context, invocation, binding, STATE)
        origin = None
    check()
    return report(view, origin)
