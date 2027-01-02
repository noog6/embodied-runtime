"""Restricted manual JobRun for the commissioned motor orders."""
import asyncio
import json
import math
from pathlib import Path
import re
import stat
import sys
import time
from hashlib import sha256
from uuid import UUID

from . import assignments, motor_balance, motor_dynamics, motor_envelope, motor_rocker, motor_stroke, motor_training
from .software import authenticate, canonical

CONTROL = Path("/run/refactory-motor")
NAME = "Reproduce Mira Gen 2 PO-0002"
REV = "23322fc995b02030a28b676d54e04658cad87884"
BROKER = "9a3f54e33b26afcc226f6c5d51ec894f2b07ff0623d2efea407fbf9f92383730"
HASHES = {
    "inertias.csv": "0f6bc23516e7a71d5e1201212e438f59416642b4bee46485f584234d99a585a2",
    "loads.csv": "639ccbdf1078db425594c03277f01296efa7a7cafc39350b520beed2b4edb9a7",
    "masses.csv": "96da1940d57551bd841eb11402dffcb3f02fbb8a9e507b50fa0294d543c05786",
    "mira.xml": "74c1321d1ef40abc57c7ffe35df5fa9191db9e52fb6df033236d9f2477d2a476",
    "motion.csv": "9e230cca999f21f7fe11ac0aee2d340a6800b2ba01a88e792f25fd84b4e080ff",
    "sensitivity.csv": "4404b964bd02dec889e68dc9ce6a63c7102f3d39c1591101d0bf955954e47cb2",
    "visual.xml": "36e738974046fa4295173e86c2582815d43a8f972dde15f47eea152523d6949b",
}


def require(condition):
    if not condition:
        raise ValueError("Unverified motor order or authority")


def selected(profile, context):
    return profile == "cog" and is_order(context.binding.job.name)


def is_order(name):
    return name in (NAME, motor_envelope.NAME, motor_balance.NAME, motor_dynamics.NAME, motor_training.NAME, motor_stroke.NAME, motor_rocker.NAME)


def validate(data):
    for key in ("job", "run", "expires"):
        require(type(data[key]) is int and data[key] > 0)
    require(data["action"] in ("submit", "inspect") and data["job"] not in (6, 8))
    require(data == dict(order="PO-0002", revision=REV, broker=BROKER, job=data["job"],
                         run=data["run"], task=str(UUID(data["task"])),
                         expires=data["expires"], action=data["action"]))


def load(current):
    path = CONTROL / "grant.json"
    for item, kind in ((CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 1024)
    raw = path.read_bytes().strip()
    data = json.loads(raw)
    validate(data)
    require(raw == canonical(data) and 0 < data["expires"] - time.time() <= 900)
    require(data["job"] == current.job.id and data["run"] == current.run.id
            and data["task"] == str(current.task.id))
    return data


async def exchange(grant, check, *, directory=None, timeout=320, limit=16384):
    async with asyncio.timeout(timeout):
        reader, writer = await asyncio.open_unix_connection(
            str((directory or CONTROL) / "ipc/order.sock"), limit=limit)
        try:
            authenticate(writer.get_extra_info("socket"))
            check()
            writer.write(sha256(canonical(grant)).hexdigest().encode())
            await writer.drain()
            pending = asyncio.create_task(reader.readuntil(b"\n"))
            try:
                while not pending.done():
                    await asyncio.wait({pending}, timeout=1)
                    check()
                return pending.result()
            finally:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
        finally:
            writer.close()


def verified(raw, grant):
    packet = json.loads(raw)
    result = packet["result"]
    token = sha256(canonical(grant)).hexdigest()
    require(raw == canonical(dict(token=token, result=result)) + b"\n")
    owner = result["owner"]
    validate(owner)
    require(owner["job"] == grant["job"] and owner["action"] == "submit")
    require(owner == grant if grant["action"] == "submit" else owner["run"] < grant["run"])
    verdict = result["assessment"]
    if verdict == "incomplete":
        require(re.fullmatch("[A-Za-z0-9_]{1,64}", result["error"]))
        return dict(owner=owner, assessment=verdict, error=result["error"]), {}
    hashes = result["hashes"]
    require(hashes.keys() == HASHES.keys())
    require(all(re.fullmatch("[0-9a-f]{64}", value) for value in hashes.values()))
    diff = sorted(k for k in HASHES if HASHES[k] != hashes[k])
    receipt = result["receipt"]
    require(receipt["order"] == "PO-0002" and receipt["revision"] == REV)
    require(receipt["packages"] == {"mujoco": "4.2.0", "numpy": "2.3.5", "trimesh": "5.2.6"})
    require(type(receipt["seconds"]) in (int, float) and math.isfinite(receipt["seconds"])
            and 0 <= receipt["seconds"] <= 300)
    require(sorted(receipt["different"]) == diff)
    require(receipt["status"] == ("review" if diff else "reproduced"))
    if verdict == "rounding_only":
        require(diff == ["inertias.csv"])
    else:
        require(verdict == receipt["status"])
    evidence = result["evidence"]
    expected = set() if verdict == "review" else {"motion.csv", "sensitivity.csv", "loads.csv"}
    require(set(evidence) == expected)
    for name, text in evidence.items():
        require(sha256(text.encode()).hexdigest() == HASHES[name])
    facts = dict(owner=owner, assessment=verdict, status=receipt["status"],
                 seconds=receipt["seconds"], different=diff, inertia_sha256=hashes["inertias.csv"])
    return facts, evidence


REPORT_LIMIT = 4000
INSTRUCTIONS = (
    'Return exactly one JSON object, no Markdown fences. Use {"report":"assessment"} '
    'with at most 4000 characters in the report or {"decline":"reason"} with at most '
    '300 characters. Escape newlines inside JSON strings. Explain the evidence, '
    'criteria, uncertainty and next experiment. A cutoff is '
    'unpowered. Simulation does not certify hardware. Identify the original run and '
    'distinguish numerical agreement from exact reproduction. Historical evidence '
    'is from a prior run.'
)


def parse_assessment(raw):
    """Keep rejected provider text out of diagnostics and subsequent prompts."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("empty_or_nontext")
    if len(raw) > 10000:
        raise ValueError("response_too_long")
    try:
        pairs = json.loads(raw, object_pairs_hook=tuple)
    except (json.JSONDecodeError, RecursionError, ValueError):
        raise ValueError("invalid_json") from None
    if not isinstance(pairs, tuple) or len(pairs) != 1:
        raise ValueError("expected_one_field")
    kind, text = pairs[0]
    if kind not in ("report", "decline"):
        raise ValueError("unexpected_field")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty_or_nontext")
    if len(text) > (REPORT_LIMIT if kind == "report" else 300):
        raise ValueError(kind + "_too_long")
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        raise ValueError("invalid_character")
    return kind, text.strip()


async def assess(backend, message, check, *, extra=''):
    errors = []
    instructions = INSTRUCTIONS + (extra or " PO-0002 uses a 0.5 mm return criterion.")
    original = instructions
    for attempt in (1, 2):
        check()
        try:
            async with asyncio.timeout(60):
                raw = await backend.respond(message, instructions=instructions, tools=())
        except TimeoutError:
            return "timeout", "", errors
        except Exception as exc:
            return "provider_error", type(exc).__name__, errors
        check()
        try:
            kind, text = parse_assessment(raw)
        except ValueError as exc:
            errors.append(str(exc))
            if attempt == 2:
                return "invalid_response", "", errors
            instructions = original + " Correct the prior format error: " + errors[0] + "."
        else:
            return kind, text, errors


async def review(app, context, invocation, binding):
    current = binding[0]
    require(sys.platform == "linux" and selected(app.profile.identifier, context))
    require(invocation == context.cost_origin == "manual" and current is context.binding)
    require(not context.simulation_authorized and not context.assignment
            and not current.job.procedure_experiment and context.repair_step is None)

    def authority():
        require(app._job_work_binding_matches(*binding) and current.job.enabled
                and str(current.job.target) == "agent:cog"
                and app.jobs.get_job(current.job.id) == current.job)

    if current.job.name == motor_rocker.NAME:
        async def receive(*args, **kwargs):
            packet = await exchange(*args, **kwargs)
            # The worker exits before validation and model assessment finish.
            # Receipt of a reply is not proof of success.
            context.rocker_reply_received = True
            context.rocker_check = None
            return packet

        return await motor_envelope.review(app, current, authority, receive, assess, motor_rocker)
    if current.job.name == motor_stroke.NAME:
        return await motor_envelope.review(app, current, authority, exchange, assess, motor_stroke)
    if current.job.name == motor_training.NAME:
        return await motor_envelope.review(app, current, authority, exchange, assess, motor_training)
    if current.job.name == motor_dynamics.NAME:
        return await motor_envelope.review(app, current, authority, exchange, assess, motor_dynamics)
    if current.job.name == motor_balance.NAME:
        return await motor_envelope.review(app, current, authority, exchange, assess, motor_balance)
    if current.job.name == motor_envelope.NAME:
        return await motor_envelope.review(app, current, authority, exchange, assess)
    grant = load(current)

    def check():
        authority()
        require(load(current) == grant)

    check()
    if grant["action"] == "submit":
        choice, value = await assignments.decision(
            app._cognition_backend,
            f"Reproduce the pinned Mira Gen 2 twin {REV} once. PO-0002 covers 84 "
            "simulation cases, 300 seconds maximum. No training, deployment or hardware.",
            'Choose {"submit":"PO-0002"} or {"decline":"reason"}.',
            {"submit": 16, "decline": 300})
        check()
        if choice == "decline":
            return False, "PO-0002 declined", value
        require(value == "PO-0002")
    check()
    facts, evidence = verified(await exchange(grant, check), grant)
    check()
    facts["historical"] = grant["action"] == "inspect"
    summary = "PO-0002 " + ("historical " if facts["historical"] else "") + facts["assessment"]
    if not evidence:
        facts["reporting"] = {"outcome": "not_attempted"}
        return False, summary + " / no assessment", canonical(facts).decode()
    message = canonical(facts).decode() + "\n" + canonical(evidence).decode()
    kind, text, errors = await assess(app._cognition_backend, message, check)
    check()
    facts["reporting"] = dict(outcome=kind, validation_errors=errors)
    if kind == "provider_error":
        facts["reporting"]["exception"] = text
    record = canonical(facts).decode()
    if kind in ("report", "decline"):
        record += f"\nCog ({kind}): {text}"
    return kind == "report", summary + " / " + kind, record
