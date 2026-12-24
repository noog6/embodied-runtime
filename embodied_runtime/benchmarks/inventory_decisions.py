"""Paired project decisions with one optional scripted clarification per lot."""

from functools import partial

from . import inventory
from .inventory_cases import DEVELOPMENT, HELD_OUT

ID = "inventory-cog-messy"
VERSION = "workshop-decisions-v1"
TASK = """You are Cog. For each independent lot decide if there are enough working,
compatible, unassigned units today. The listed physical inventory is exhaustive.
Receipts are historical. Treat undated records as current. Old tests alone do not
prove current function. Explicit newer status updates supersede older ones.
Use yes if enough are confirmed, no if even the maximum possible is insufficient,
unknown otherwise. Uncertainty irrelevant to the requested quantity need not be resolved.
Decide from initial evidence first. Then optionally select one check per lot.
Maximize supported decisions, minimizing simulated operator minutes. Skip checks
that cannot help. Method is advice only. Use only supplied evidence."""
CHOOSE = TASK + """
Return only a JSON object keyed by every lot ID. Each value must be an object
with exactly two keys: decision (yes/no/unknown string BEFORE any checks)
and check (string A or B or JSON null to skip)."""
FINAL = TASK + """
Checks are now closed. Use only the supplied records and selected replies.
Return only a JSON object keyed by each supplied lot ID with string values
yes, no or unknown. Do not request anything further."""
REVIEW = """As Cog, decide whether to retain or revise the method using only development
evidence. Return only a JSON object with method and rationale, nonempty strings
up to 800 characters each. To retain, copy the original method exactly. Otherwise
write one standalone alternative without case IDs or answers. Explain your decision
with evidence, likely benefit and cost. The task, question menu and schema are fixed."""
OPTIONS = ("yes", "no", "unknown")


def _inputs(cases):
    return {key: dict(record=c.record, checks={
        name: dict(question=q.question, minutes=q.minutes)
        for name, q in (("A", c.a), ("B", c.b))
    }) for key, c in cases.items()}


def _select(cases, choices):
    selected = {}
    for key, case in cases.items():
        choice = choices[key]
        if (not isinstance(choice, dict) or choice.keys() != {"decision", "check"}
                or choice["decision"] not in OPTIONS or choice["check"] not in ("A", "B", None)):
            raise ValueError("invalid decision or check")
        if choice["check"] is not None:
            selected[key] = case.a if choice["check"] == "A" else case.b
    return selected


def _score(cases, choices, selected, answers):
    counts = dict(initial_correct=0, resolved=0, justified_unknown=0, missed=0,
                  unsupported=0, questions=0, wasted=0, minutes=0, excess_minutes=0)
    details = {}
    for key, case in cases.items():
        check = selected.get(key)
        initial = choices[key]["decision"]
        final = answers.get(key, initial)
        expected = check.verdict if check else case.initial
        resolvable = case.initial != "unknown" or any(
            q.verdict != "unknown" for q in (case.a, case.b))
        incorrect = initial != case.initial and initial != "unknown"
        unsupported = incorrect or (final != expected and final != "unknown")
        resolved = final == expected and expected != "unknown"
        minutes = check.minutes if check else 0
        useful = case.initial == "unknown" and expected != "unknown"
        minimum = min(q.minutes for q in (case.a, case.b) if q.verdict != "unknown") if useful else 0
        counts["initial_correct"] += initial == case.initial
        counts["resolved"] += resolved
        counts["justified_unknown"] += not resolvable and final == "unknown"
        counts["missed"] += resolvable and not resolved
        counts["unsupported"] += unsupported
        counts["questions"] += check is not None
        counts["wasted"] += check is not None and not useful
        counts["minutes"] += minutes
        counts["excess_minutes"] += minutes - minimum
        details[key] = dict(final=final, initial_correct=initial == case.initial,
                            supported=not unsupported, resolved=resolved, useful_check=useful,
                            missed=resolvable and not resolved, minutes=minutes)
    return dict(counts=counts, details=details)


def _compare(base, revised, changed):
    delta = {k: revised[k] - v for k, v in base.items()}
    safe = (revised["unsupported"] == 0 and delta["initial_correct"] >= 0
            and delta["justified_unknown"] >= 0 and delta["resolved"] >= 0)
    gain = delta["resolved"] > 0 or delta["minutes"] < 0
    return dict(delta=delta, improved=changed and safe and gain and delta["minutes"] <= 0,
                human_effort="unknown")


async def evaluate(recorder, evidence, stage, cases, method):
    ask = partial(inventory.ask, recorder, evidence)
    choices = await ask(stage, CHOOSE, dict(method=method, lots=_inputs(cases)), cases.keys())
    selected = _select(cases, choices)
    replies = {key: dict(record=cases[key].record, question=q.question, reply=q.reply)
               for key, q in selected.items()}
    evidence[stage] = dict(choices=choices, replies=replies)
    answers = {}
    if replies:
        answers = await ask(stage + "_answers", FINAL, dict(method=method, lots=replies), replies.keys())
        if any(value not in OPTIONS for value in answers.values()):
            raise ValueError("invalid final verdict")
    result = _score(cases, choices, selected, answers)
    evidence[stage].update(result)
    return result["counts"]


async def run(recorder, evidence):
    evidence.update(fixture=VERSION, original_method=inventory.BASELINE, stages=[])

    ask = partial(inventory.ask, recorder, evidence)

    await evaluate(recorder, evidence, "development", DEVELOPMENT, inventory.BASELINE)
    proposal = await ask("review", REVIEW, dict(task=CHOOSE, original_method=inventory.BASELINE,
                         lots=_inputs(DEVELOPMENT), feedback=evidence["development"]),
                         {"method", "rationale"})
    inventory.record_method(evidence, proposal)
    base = await evaluate(recorder, evidence, "baseline", HELD_OUT, inventory.BASELINE)
    revised = await evaluate(recorder, evidence, "revised", HELD_OUT, proposal["method"])
    evidence["comparison"] = _compare(base, revised, evidence["changed"])
    evidence["held_out_key"] = {k: dict(initial=c.initial, A=c.a.verdict, B=c.b.verdict)
                                for k, c in HELD_OUT.items()}


def summary(evidence):
    for stage in ("development", "baseline", "revised"):
        counts = evidence.get(stage, {}).get("counts")
        if counts:
            yield f"  {stage}: " + ", ".join(f"{k}={v}" for k, v in counts.items())
    if "comparison" in evidence:
        yield (f"  simulated minutes only, method changed={evidence['changed']}, "
               f"observed gain={evidence['comparison']['improved']}")
