"""Shared sweep transport and PO-0003 data-only adapter. No simulator dependencies in Cog."""
from collections import defaultdict
import csv
from hashlib import sha256
import io
import itertools
import json
import math
from pathlib import Path
import stat
import sys
import time
from uuid import UUID

from . import assignments
from .software import canonical

ORDER = "PO-0003"
DESCRIPTION = "fixed-body bilateral load sweep"
NAME = "Mira Gen 2 mechanical envelope PO-0003"
CONTROL = Path("/run/refactory-envelope")
WORKER = "3131025e605e100851b611fc38e8826a3c6c200bca99d8c349dd06d1fda6c9c4"
REV = "23322fc995b02030a28b676d54e04658cad87884"
AXES = ("load_N_each", "pack_V", "guide_N", "play_deg", "cap_pct")
FIELDS = [*AXES, "left_out_mm", "right_out_mm", "left_error_mm", "right_error_mm",
          "overrun_mm", "closure_mm", "crank_Nm", "min_pack_V", "min_hip_V",
          "min_small_V", "cutoff", "tilt_deg", "reach_ms", "pass"]


def require(ok):
    if not ok:
        raise ValueError("Invalid motor sweep evidence or authority")


def count(plan):
    require(isinstance(plan, dict) and set(plan) == set(AXES))
    for k, low, high, limit in zip(AXES, [0, 6.4, 0, 0, 70], [8, 8.4, 1.3, 4, 110],
                                    [65, 5, 5, 6, 5]):
        values = plan[k]
        require(isinstance(values, list) and 1 <= len(values) <= limit
                and all(type(x) in (int, float) and low <= x <= high for x in values)
                and values == sorted(set(values)))
    n = math.prod(map(len, plan.values()))
    require(n <= 4000 and plan[AXES[0]][0] == 0 and len(plan[AXES[0]]) > 1)
    return n


def load(current, contract=None):
    contract = contract or sys.modules[__name__]
    path = contract.CONTROL / "grant.json"
    for item, kind in ((contract.CONTROL, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(info.st_size <= 4096)
    raw = path.read_bytes()
    g = json.loads(raw)
    contract.count(g["plan"])
    source = g["source"]
    require(type(source) is int and 0 < source <= current.run.id)
    require(type(g["expires"]) is int and 0 < g["expires"] - time.time() <= getattr(contract,"TTL",2400))
    require(raw == canonical(dict(job=current.job.id, run=current.run.id, source=source,
        task=str(current.task.id), action="submit" if current.run.id == source else "inspect",
        expires=g["expires"], order=contract.ORDER, revision=REV, worker=contract.WORKER, plan=g["plan"])))
    return g


def summarize(plan, table):
    """Use the original unrounded pass flag. Never bridge a failed load."""
    n = count(plan)
    rows = csv.reader(io.StringIO(table), strict=True)
    require(next(rows) == FIELDS)
    loads = plan[AXES[0]]
    passed = dict.fromkeys(loads, 0)
    totals = {k: dict.fromkeys(plan[k], 0) for k in AXES[1:]}
    first = {}
    nominal = {}
    cutoffs = recovered = 0
    grid = itertools.product(*(plan[k] for k in AXES))
    for expected, row in itertools.zip_longest(grid, rows):
        require(expected is not None and row is not None and len(row) == len(FIELDS))
        values = tuple(map(float, row))
        require(all(map(math.isfinite, values)) and values[:5] == expected)
        load, v, guide, play, cap = expected
        error = max(values[7:9])
        require(values[-1] in (0, 1) and values[15] in (0, 1) and min(values[7:11]) >= 0)
        ok = int(values[-1])
        cutoffs += int(values[15])
        if ok:
            require(not values[15] and error <= .5 and min(values[5:7]) >= 14.5
                    and values[9] <= .25 and values[10] <= .1)
        passed[load] += ok
        for k, value in zip(AXES[1:], expected[1:]):
            totals[k][value] += ok
        group = expected[1:]
        if not ok:
            first.setdefault(group, load)
        elif group in first:
            recovered += 1
        if (guide, play, cap) == (.65, 1.5, 100):
            pair = nominal.setdefault(str(v), dict(last_pass=None, first_fail=None))
            if pair["first_fail"] is None:
                pair["last_pass" if ok else "first_fail"] = [load, error]
    groups = n // len(loads)
    prefix = None
    for load, successes in passed.items():
        if successes != groups:
            break
        prefix = load
    levels = {k: {str(x): round(100 * hits * len(axis) / n, 3)
                  for x, hits in axis.items()} for k, axis in totals.items()}
    spans = {k: round(max(axis.values()) - min(axis.values()), 3)
             for k, axis in levels.items() if len(axis) > 1}
    return dict(cases=n, passed=sum(passed.values()), cutoffs=cutoffs,
                all_pass_through_N=prefix, groups_per_load=groups,
                passing_groups=[[x, y] for x, y in passed.items()],
                pass_rows_after_first_failure=recovered, nominal_by_V_N_and_error_mm=nominal,
                pass_percent_by_level=levels,
                sensitivity_pp=sorted(spans.items(), key=lambda item: -item[1]))


def verified(raw, g, contract=None):
    contract = contract or sys.modules[__name__]
    require(g["order"] == contract.ORDER and g["worker"] == contract.WORKER and g["revision"] == REV)
    packet = json.loads(raw)
    require(raw == canonical(packet) + b"\n" and packet["token"] == sha256(canonical(g)).hexdigest())
    receipt = packet["receipt"]
    owner = receipt["owner"]
    require(type(owner["expires"]) is int)
    expected = dict(g, action="submit", run=g["source"], expires=owner["expires"],
                    task=str(UUID(owner["task"])))
    require(canonical(owner) == canonical(expected))
    if g["action"] == "submit":
        require(owner == g)
    require(receipt["status"] == "complete" and receipt["rows"] == contract.count(g["plan"]))
    require(type(receipt["seconds"]) in (float, int) and 0 <= receipt["seconds"] <= getattr(contract,"LIMIT",1800))
    require(receipt["sha256"] == sha256(packet["csv"].encode("ascii")).hexdigest())
    if hasattr(contract,"verify_manifest"):
        contract.verify_manifest(receipt)
    stats = contract.summarize(g["plan"], packet["csv"])
    facts = dict(order=contract.ORDER, job=g["job"], source=g["source"], task=owner["task"],
                 historical=g["action"] == "inspect", revision=REV, worker=contract.WORKER,
                 seconds=receipt["seconds"], batch="complete", csv=receipt["sha256"],
                 plan_sha256=sha256(canonical(g["plan"])).hexdigest(), cases=stats["cases"],
                 **contract.highlights(stats))
    if hasattr(contract,"verify_manifest"):
        facts["manifest"] = receipt["manifest"]
    return facts, stats


def highlights(stats):
    return dict(passed=stats["passed"], all_pass_through_N=stats["all_pass_through_N"],
                sensitivity_pp=stats["sensitivity_pp"], nominal=stats["nominal_by_V_N_and_error_mm"])


async def review(app, current, authority, exchange, assess, contract=None):
    contract = contract or sys.modules[__name__]
    order = contract.ORDER
    limit = getattr(contract,"LIMIT",1800)
    g = load(current, contract)

    def check():
        authority()
        require(load(current, contract) == g)

    check()
    if g["action"] == "submit":
        plan = g["plan"]
        details = contract.decision_plan(plan) if hasattr(contract, "decision_plan") else canonical(plan).decode()
        kind, value = await assignments.decision(
            app._cognition_backend,
            f"{order} authorizes one {contract.DESCRIPTION}, {contract.count(g['plan'])} "
            f"episodes, {limit} s maximum. Simulation only. Plan {details}",
            f'Choose {{"submit":"{order}"}} or {{"decline":"reason"}}.',
            {"submit": 16, "decline": 300})
        check()
        if kind == "decline":
            return False, f"{order} declined", value
        require(value == order)
    packet = await exchange(g, check, directory=contract.CONTROL, timeout=limit+50, limit=1100000)
    check()
    facts, stats = verified(packet, g, contract)
    message = canonical(dict(facts=facts, plan=g["plan"], statistics=stats)).decode()
    extra = contract.EXTRA
    kind, text, errors = await assess(app._cognition_backend, message, check, extra=extra)
    check()
    facts["reporting"] = dict(outcome=kind, validation_errors=errors)
    if kind == "provider_error":
        facts["reporting"]["exception"] = text
    report = canonical(facts).decode()
    if kind in ("report", "decline"):
        report += f"\nCog ({kind}): {text}"
    return kind == "report", f"{order} source RUN{g['source']} / {kind}", report


EXTRA = (" PO-0003 fixed torso, both slides, added N per side. Use the observed grid, "
             "report the all-pass prefix and nominal margins, rank sensitivity by pass-rate "
             "span across levels (percentage points, not probabilities). Nominal is 0.65 N "
             "guide friction, 1.5 degrees play, 100% of 0.095 Nm small servo cap. Criteria "
             "use unrounded values, 14.5 mm extension, final 150 ms return within 0.5 mm, overrun <0.25 mm, closure "
             "<0.1 mm and no cutoff. Recommend mechanical changes, calibration measurements "
             "and whether to proceed to balance simulations. No gait or hardware verdict.")
