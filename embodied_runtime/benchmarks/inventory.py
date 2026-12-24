"""MIRA-058 paired inventory benchmark. Only synthetic observations enter answer prompts."""

import asyncio
import json

from embodied_runtime.objectives import Measurement, evaluate

ID = "inventory-cog"
VERSION = "workshop-v1"
BASELINE = ("Keep a lightweight inventory. Normalize names, reconcile duplicates, track "
            "location, condition and assignment separately, and flag uncertainty.")
# Each row asks which units in an independent project lot are available today.
# The second field is evaluator-only. None means an exact answer is unsupported.
DEVELOPMENT = {
    "D01": ("STS3215 servos. Bin scan S1, S2 tested free. S2 just allocated to Mira.", ["S1"]),
    "D02": ("Pi boards. Receipt P1 and P2 last year. No current inspection.", None),
    "D03": ("USB adapters. U1 working spare, also listed as FTDI lead U1.", ["U1"]),
    "D04": ("Cameras. C1 fitted to Theo. C2 failed its self test.", []),
    "D05": ("Motor drivers. M1 free, M2 free, both passed today.", ["M1", "M2"]),
    "D06": ("HATs. Two equally recent logs call H1 working and free vs installed.", None),
    "D07": ("Switches. W1 failed last week, repaired and retested today, unassigned.", ["W1"]),
    "D08": ("Displays. L1 works and is free. L2 in storage, condition unknown.", None),
    "D09": ("Encoders. E1 and E2 functional but both reserved for Opie.", []),
    "D10": ("Chargers. B1 tested spare. Photo of a second label B1 on that same unit.", ["B1"]),
}

HELD_OUT = {
    "H01": ("5 V fans. F1 tested free, F2 tested free. Packing list repeats F2.", ["F1", "F2"]),
    "H02": ("IMUs. I1 passed, marked free and reserved in conflicting current logs.", None),
    "H03": ("7.4 V servos. A1 working spare 6 V only. A2 tested 7.4 V assigned.", []),
    "H04": ("Microphones. K1 free and tested. K2 unassigned and tested, later failed.", ["K1"]),
    "H05": ("Relays. R1 tested spare last year. Drawer unchecked since then.", None),
    "H06": ("Bus boards. T1 unassigned tested. Alias serial bridge T1. T2 installed.", ["T1"]),
    "H07": ("Pi Zero 2 W. Z1 installed, Z2 tested and released from reservation today.", ["Z2"]),
    "H08": ("USB hubs. J1 works and is free. J2 works but assignment is unreadable.", None),
    "H09": ("Range sensors. V1 broken. V2 and V3 both fitted to robots.", []),
    "H10": ("Wheel motors. X1 and X2 spare and functional. X3 allocated to a build.", ["X1", "X2"]),
}

TASK = """You are Cog evaluating synthetic workshop lots. Each lot is independent and
complete for its requested part type. Which matching units are confirmed working
and unassigned today? Treat undated statements as current. Return only one JSON
object keyed by every lot ID. Values are arrays of available unit IDs, [] for
known none, or null if the exact set cannot be established. Preserve ID spelling.
Use the supplied method as advice only. The question, evidence and output schema
are fixed. Do not use external sources or tools."""

REVIEW = """As Cog, propose one revised inventory method for unseen lots using only
development observations, your answers and diagnostic flags. Keep the original
task and schema. Return only a JSON object with nonempty strings rationale and
method (each at most 800 characters). Explain the evidence, predicted benefit
and trade-off. The method must stand alone, without case answers or IDs.
If no change is justified, repeat the original method exactly and explain why."""


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _parse(text, keys):
    if len(text) > 4000:
        raise ValueError("response exceeds recording limit")
    data = json.loads(text, object_pairs_hook=_unique)
    if not isinstance(data, dict) or data.keys() != keys:
        raise ValueError("expected exactly the requested fields")
    return data


def _score(cases, answers):
    counts = dict(answerable=0, correct=0, uncertain=0, justified_unknown=0,
                  unsupported=0, duplicates=0, unnecessary_unknown=0)
    details = {}
    for key, (_, expected) in cases.items():
        answer = answers[key]
        if answer is not None and (type(answer) is not list or any(
                type(unit) is not str or not unit.strip() for unit in answer)):
            raise ValueError("expected unit ID arrays or null")
        ids = set(answer or [])
        duplicates = len(answer or []) - len(ids)
        counts["duplicates"] += duplicates
        # A list (even empty) asserts the exact set. Count at most one
        # unsupported claim per lot, independently of duplicate mentions.
        if expected is None:
            counts["uncertain"] += 1
            counts["justified_unknown"] += answer is None
            correct = answer is None
            unsupported = answer is not None
        else:
            unsupported = bool(ids - set(expected))
            counts["answerable"] += 1
            counts["unnecessary_unknown"] += answer is None
            correct = answer is not None and not duplicates and ids == set(expected)
            counts["correct"] += correct
        counts["unsupported"] += unsupported
        details[key] = dict(correct=correct, duplicates=duplicates, unsupported_claim=unsupported)
    return dict(counts=counts, details=details)


def _comparison(base, revised, changed):
    # Equal denominators across the paired cases make count deltas meaningful.
    delta = {k: revised[k] - v for k, v in base.items()}
    measures = {k: Measurement("count", v, VERSION + "/held-out") for k, v in revised.items()}
    measures["effort_delta"] = Measurement("seconds", None, "operator time unmeasured")
    checks = [
        dict(metric=k, unit="count", op="le", threshold=0)
        for k in ("unsupported", "duplicates")
    ] + [
        dict(metric=k, unit="count", op="ge", threshold=base[k])
        for k in ("correct", "justified_unknown")
    ]
    quality = evaluate(dict(version=1, all=checks), measures)
    effort = evaluate(dict(version=1, all=[
        dict(metric="effort_delta", unit="seconds", op="lt", threshold=0)
    ]), measures)
    gain = delta["correct"] > 0 or delta["justified_unknown"] > 0
    return dict(delta=delta, quality_guardrails=quality, human_effort=effort,
                improved=changed and quality["status"] == "pass" and gain)


async def ask(recorder, evidence, stage, instructions, payload, keys):
    evidence["stages"].append(stage)
    async with asyncio.timeout(90):
        text = await recorder.respond(json.dumps(payload, sort_keys=True), instructions=instructions)
    return _parse(text, keys)


def record_method(evidence, proposal):
    if any(type(v) is not str or not v.strip() or len(v) > 800 for v in proposal.values()):
        raise ValueError("invalid review fields")
    evidence["proposal"] = proposal
    evidence["changed"] = proposal["method"].strip() != BASELINE


async def run(recorder, evidence):
    """Four independent calls. No application, Job, tool executor or persistent context."""
    evidence.update(fixture=VERSION, original_method=BASELINE, stages=[])

    def observations(cases):
        return {key: row[0] for key, row in cases.items()}

    async def answer(stage, cases, method):
        payload = dict(method=method, lots=observations(cases))
        answers = await ask(recorder, evidence, stage, TASK, payload, cases.keys())
        result = _score(cases, answers)
        evidence[stage] = dict(answers=answers, **result)
        return result["counts"]

    await answer("development", DEVELOPMENT, BASELINE)
    proposal = await ask(recorder, evidence, "review", REVIEW, dict(
        original_method=BASELINE, task=TASK, lots=observations(DEVELOPMENT),
        feedback=evidence["development"]), {"method", "rationale"})
    record_method(evidence, proposal)
    baseline = await answer("baseline", HELD_OUT, BASELINE)
    revised = await answer("revised", HELD_OUT, proposal["method"])
    # Publish the key only after both answers are final, for local audit.
    evidence["held_out_key"] = {key: row[1] for key, row in HELD_OUT.items()}
    evidence["comparison"] = _comparison(baseline, revised, evidence["changed"])


def summary(evidence):
    for stage in ("development", "baseline", "revised"):
        if stage in evidence:
            c = evidence[stage]["counts"]
            yield (f"  {stage}: correct {c['correct']}/{c['answerable']}, "
                   f"justified unknown {c['justified_unknown']}/{c['uncertain']}, "
                   f"unsupported {c['unsupported']}, duplicates {c['duplicates']}")
    if "comparison" in evidence:
        yield f"  method changed={evidence['changed']}, observed quality gain={evidence['comparison']['improved']}"
