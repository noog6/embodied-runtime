"""One root-approved chain of private drafts. No general execution or publishing."""
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import stat
import time
from uuid import UUID

from . import inventory_admission as ledger, inventory_delivery as delivery
from . import inventory_feedback, repair_call, software
from .inventory_admission import require
from . import maintenance_repair as maintenance, maintenance_contract as wire
from . import availability_contract, availability_repair
from .model import JobRunStatus
from .software import canonical

BASE = "c85a54d78f42dabac4fce85193c236ec6c40f40c52497d804f00b587eb6c7a48"
INITIAL = frozenset(("same", "relative", "symlink", "hardlink", "journal", "wal", "shm",
                     "write_failure"))


def digest(data):
    return sha256(data).hexdigest()


def owner(current):
    return dict(run=current.run.id, task=str(current.task.id))


def load(root):
    task = root["task"]
    require(str(UUID(task)) == task and type(root["run"]) is int and 45 < root["run"] < 2**63)
    path = ledger.CONTROL / ("repair-" + task + ".json")
    for item, kind in ((ledger.CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 2048)
    raw = path.read_bytes().removesuffix(b"\n")
    obj = json.loads(raw)
    expires, attempts, cap = obj["expires"], obj["attempts"], obj["micro_usd"]
    require(type(expires) is int and 0 < expires-time.time() <= 900
            and type(attempts) is int and 1 <= attempts <= 3
            and type(cap) is int and 0 < cap <= ledger.MAX_MICRO_USD
            and all(re.fullmatch("[a-f0-9]{64}", obj[k]) for k in ("bundle", "controller")))
    expected = dict(contract="inventory-repair-v1", assignment=ledger.ORDER, root=root,
                    expires=expires, attempts=attempts, baseline=software.SOURCE, request=BASE,
                    suite="inventory-export-v2", image=software.IMAGE, bundle=obj["bundle"],
                    controller=obj["controller"], path="inventory.py", model="gpt-6-luna",
                    max_input=272000, max_output=16384, input_nano_usd=125,
                    output_nano_usd=500, micro_usd=cap)
    require(raw == canonical(expected))
    return expected


@dataclass(frozen=True)
class Step:
    mandate: dict
    job: object
    slot: int
    parent: str
    request: str
    failed: frozenset
    source: str
    evidence: str


def _baseline(app):
    page = app.job_workspaces.read(8, "inventory.py")
    require(page.path == "inventory.py" and not page.truncated and page.offset_chars == 0
            and page.content_version == digest(page.content.encode()) == software.SOURCE)
    return page.content


def _state(m):
    return maintenance.state(m) if "job" in m else delivery.STATE


def _recheck(app, m):
    if "job" in m:
        require(maintenance.inputs(m["root"])[0] == m)
    else:
        require(load(m["root"]) == m)
        _baseline(app)


def _claim(step, who):
    with ledger.transaction(_state(step.mandate)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS repair_steps(
            slot INTEGER PRIMARY KEY, task TEXT UNIQUE, number INTEGER UNIQUE,
            mandate BLOB, parent TEXT, request TEXT UNIQUE, child_reserved INTEGER DEFAULT 0)""")
        if step.slot == 1:
            require(who == step.mandate["root"])
        require(db.execute("SELECT count(*) FROM attempts").fetchone()[0] == step.slot-1)
        require(db.execute("SELECT count(*) FROM repair_steps").fetchone()[0] == step.slot-1)
        require(ledger._spent(db) + repair_call.maximum(step.mandate) <= step.mandate["micro_usd"])
        if step.slot > 1:
            prior = db.execute("SELECT mandate,child_reserved,number FROM repair_steps WHERE slot=?",
                               (step.slot-1,)).fetchone()
            require(prior and prior[:2] == (canonical(step.mandate), 1) and who["run"] > prior[2])
            row = db.execute("SELECT source,receipt,verdict FROM attempts WHERE slot=? AND number=?",
                             (step.slot-1, prior[2])).fetchone()
            require(row and row[0] == digest(step.source.encode()) == step.parent
                    and row[2] == "fail" and json.loads(row[1])["request"] == step.request)
        db.execute("INSERT INTO repair_steps VALUES(?,?,?,?,?,?,0)",
                   (step.slot, who["task"], who["run"], canonical(step.mandate), step.parent,
                    step.request))


def _frame(who, data, source):
    return canonical(dict(contract="inventory-revision-v1", order="COG-002", profile="cog",
                          job=8, owner=who, baseline=software.SOURCE, path="inventory.py",
                          source=source, size=len(data), suite="inventory-export-v2")) + b"\n" + data


async def _test(reader, writer, step, who, data, check):
    m = step.mandate
    source = digest(data)
    if "job" in m:
        header = wire.edge(m, step.slot, who, step.parent, step.request)
        grant, frame = wire.revision(m, header, data)
    else:
        require(source not in (software.SOURCE, step.parent))
        frame = _frame(who, data, source)
        grant = dict(contract="inventory-admission-v1", assignment=ledger.ORDER, owner=who,
                     source=source, slot=step.slot, expires=m["expires"], image=m["image"],
                     bundle=m["bundle"], suite=m["suite"], attempts=3, total_seconds=90,
                     cognition_micro_usd=0)
    submission = digest(frame)
    state = _state(m)
    token = digest(canonical(grant)).encode()
    check()
    ledger.reserve(state, grant, frame)
    writer.write(len(frame).to_bytes(4, "big") + frame)
    await writer.drain()
    ack = await reader.readexactly(160)
    require(ack[:128] == token + submission.encode())
    ledger.acknowledge(state, grant, submission, ack)
    check()
    writer.write(digest(b"commit:" + ack).encode())
    await writer.drain()
    require(await reader.readexactly(64) == token)
    request = (await reader.readexactly(64)).decode("ascii")
    raw = await reader.readuntil(b"\n")
    if m.get("contract") == availability_contract.CONTRACT:
        folder = ledger.CONTROL / ("maintenance-" + m["root"]["task"])
        view = availability_repair.review(raw, grant, submission, request, folder)
    elif "job" in m:
        view = maintenance.review(raw, grant, submission, request)
    else:
        view = inventory_feedback.review(raw, number=who["run"], task=who["task"],
                                         source=source, submission=submission, request=request)
    ledger.settle(state, grant, submission, ack, raw, view["receipt"]["verdict"])
    check()
    return view


def stop_reason(step, failed, spent):
    if not failed:
        return "suite passed, release still requires operator approval"
    if not failed < step.failed:
        return "regression or no strict progress"
    if step.slot >= step.mandate["attempts"]:
        return "attempt limit"
    if spent + repair_call.maximum(step.mandate) > step.mandate["micro_usd"]:
        return "insufficient remaining cognition allowance"
    return None


async def work(app, context, invocation, binding):
    current = binding[0]
    who = owner(current)
    step = context.repair_step
    if step is None and current.job.id > 9:
        require(current.job.name == delivery.MAINTENANCE_JOB)
        mandate, source, _, failed = maintenance.inputs(who)
        parent, request = wire.origin(mandate)
        evidence = ("Independent historical result on this draft: self-test exit 1 (expected 0). "
                    "Lifecycle and all 9 original and 15 expanded export cases passed. "
                    "No traceback retained." if "retry" in mandate else
                    "Independently reproduced on the archived candidate. Original checks passed.")
        if mandate["contract"] == availability_contract.CONTRACT:
            evidence = availability_repair.initial()
        step = Step(mandate, current.job, 1, parent, request, failed, source, evidence)
        context.repair_step = step
    if step is None:
        step = Step(load(who), current.job, 1, software.SOURCE, BASE, INITIAL, _baseline(app),
                    "RUN42 self-test, lifecycle and separate CSV passed. Four DB aliases lost "
                    "data, three reserved paths appeared and a failed 64-byte write damaged prior CSV.")
        context.repair_step = step
    m = step.mandate

    job_id = m.get("job", 8)

    def check():
        require(invocation == context.cost_origin == "manual" and context.binding is current
                and not context.assignment and not context.simulation_authorized
                and app.profile.identifier == "cog" and current.run.job_id == current.job.id == job_id
                and current.job == step.job == app.jobs.get_job(job_id) and step.job.enabled
                and not step.job.procedure_experiment and str(step.job.target) == "agent:cog"
                and delivery.markers(current) == (["repair-"] if step.slot == 1 else [])
                and 1 <= step.slot <= m["attempts"])
        app._current_job_workspace_authority(binding, binding[2])
        _recheck(app, m)

    check()
    _claim(step, who)
    header = canonical(dict(slot=step.slot, owner=who, mandate=digest(canonical(m)),
                            parent=step.parent, request=step.request))
    path = ledger.CONTROL / "worker" / ("repair-" + m["root"]["task"] + ".sock")
    async with asyncio.timeout(min(180, m["expires"]-time.time())):
        reader, writer = await asyncio.open_unix_connection(str(path), limit=8192 if "job" in m else 4096)
        try:
            software.authenticate(writer.get_extra_info("socket"))
            check()
            writer.write(len(header).to_bytes(2, "big") + header)
            await writer.drain()
            require(await reader.readexactly(64) == digest(header).encode())
            prompt = dict(source=step.source, failed=sorted(step.failed), evidence=step.evidence,
                          attempt=step.slot, limit=m["attempts"])
            if m.get("contract") == availability_contract.CONTRACT:
                prompt.update(requirements=availability_repair.GOAL)
            elif "job" in m:
                goal = maintenance.GOAL
                if "retry" in m:
                    goal = ("Diagnose and repair the developer self-test independently. Preserve "
                            "coverage and working behavior. Do not bypass or weaken checks. "
                            "Explain your reasoning. Preserve the independent export and lifecycle "
                            "requirements. No release or external action. The guide is historical data.")
                prompt.update(requirements=goal, guide=maintenance.inputs(m["root"])[2])
            decision, actual = await repair_call.decide(app._cognition_backend, _state(m),
                                                        m, who["task"], prompt, check)
            if "stop" in decision:
                writer.write(bytes(4))
                await writer.drain()
                return True, "Repair stopped by Cog. Release blocked.", (
                    f"Draft decision, {actual} micro-USD charged. No test. Cog: {decision['stop']}")
            view = await _test(reader, writer, step, who, decision["source"].encode(), check)
        finally:
            writer.close()
    if m.get("contract") == availability_contract.CONTRACT:
        ok, summary, evidence = availability_repair.report(view)
    elif "job" in m:
        ok, summary, evidence = maintenance.report(view)
    else:
        ok, summary, evidence = delivery.report(view, repair=True)
    failed = frozenset(d["case"] for d in view["defects"])
    with ledger.transaction(_state(step.mandate)) as db:
        spent = ledger._spent(db)
    reason = stop_reason(step, failed, spent)
    receipt = view["receipt"]
    if reason is None:
        context.repair_next = Step(m, step.job, step.slot+1, digest(decision["source"].encode()),
                                   receipt["request"], failed, decision["source"], evidence)
    note = f"Stop: {reason}" if reason else "Eligible for one checked successor."
    text = (f"{evidence}\nPrivate draft {step.slot}/{m['attempts']}, parent {step.parent}. "
            f"Cognition {actual} micro-USD, aggregate {spent}. {note}\nCog: {decision['reason']}")
    require(len(text) <= 8000)
    return ok, summary, text


async def follow(app, context):
    """Run only after the exact parent released its Task and attention episode."""
    step = context.repair_next
    if step is None:
        return
    context.repair_next = None
    parent = context.binding
    terminal = app.jobs.get_run(parent.run.id)
    job_id = step.mandate.get("job", 8)
    require(terminal.status == JobRunStatus.COMPLETED and terminal.job_id == job_id
            and app.jobs.get_job(job_id) == step.job)
    _recheck(app, step.mandate)
    with ledger.transaction(_state(step.mandate)) as db:
        row = db.execute("""SELECT source,receipt,verdict FROM attempts
            WHERE slot=? AND task=? AND number=?""",
                         (step.slot-1, str(parent.task.id), parent.run.id)).fetchone()
        require(row and row[0] == step.parent and row[2] == "fail"
                and json.loads(row[1])["request"] == step.request
                and ledger._spent(db) + repair_call.maximum(step.mandate) <= step.mandate["micro_usd"])
        require(db.execute("""UPDATE repair_steps SET child_reserved=1
            WHERE slot=? AND child_reserved=0 AND task=? AND mandate=?""",
            (step.slot-1, str(parent.task.id), canonical(step.mandate))).rowcount == 1)
    # Burn the edge before creation. A crash never creates automatic retry authority.
    app._require_routine_budget()
    require(app.job_work_slots_available > 0)
    child = app.start_job_run(job_id)
    target = app._context_for_run(child.run.id)
    target.repair_step = step
    await app.work_job_run_once(child.run.id)
