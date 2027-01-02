"""Verify the PO-0006 holdout table separately from the optimizer ledger."""
import csv
import io
import itertools
import json
import math
from pathlib import Path
import re

from .motor_envelope import require
from .software import canonical

NAME = "Mira Gen 2 gait training PO-0006"
ORDER = "PO-0006"
DESCRIPTION = "four-family CMA-ES training campaign including held-out simulation checks"
CONTROL = Path("/run/refactory-training")
TTL = 44100
LIMIT = 43200
WORKER = "ffdbb5dee02b48c203d87d0432c2a08d4a16678843efc150a9a135114adec013"
EXTRA = (
    " PO-0006 simulation-only training. Compare generation 0, intermediate and final CMA-ES "
    "means on held-out checks. Both resolutions must pass for a pair. Group by family and "
    "side. Penguin alternates, Rocker pitches, Hybrid blends, Gorilla moves both outer "
    "limbs together with at most 3 percent relative phase. Discuss centre support and slip. "
    "Success needs >=10 mm forward with positive movement every cycle, drift <=10 mm, "
    "yaw <=10 deg, closure <0.1 mm, overrun <0.25 mm, settled and no non-pad strike, "
    "cutoff or 45 deg fall. Compare counts, not success probabilities. No hardware or "
    "deployment verdict. Flag regressions and propose the next simulation. No raw video "
    "or training rows supplied.")
KINDS = ("Penguin", "Rocker", "Hybrid", "Gorilla")
FULL = dict(seed=6006, generations=50, population=24, checkpoints=[0,10,25,40,50], scenarios=5)
PILOT = dict(seed=6006, generations=6, population=6, checkpoints=[0,2,4,6], scenarios=1)
# Pack voltage, floor friction, core mass multiplier, play multiplier, guide multiplier.
TESTS = ((7.4,.85,1.,1.,1.), (6.4,.65,1.04,1.25,1.2), (8.4,1.05,.96,.8,.85),
         (7.,1.1,1.05,.75,1.25), (7.9,.62,.95,1.3,.8))


def allocation(plan):
    if canonical(plan) not in (canonical(FULL), canonical(PILOT)):
        raise ValueError("Expected pinned campaign")
    training = len(KINDS)*plan["generations"]*plan["population"]*2
    checks = len(KINDS)*len(plan["checkpoints"])*plan["scenarios"]*2*2
    return training, checks


def count(plan):
    return sum(allocation(plan))


def decision_plan(plan):
    training, checks = allocation(plan)
    return (
        f"Seed {plan['seed']}. Two disjoint episode sets. "
        f"Training = {len(KINDS)} families × {plan['generations']} generations × "
        f"{plan['population']} individuals (incumbent included) × 2 leads = {training} episodes. "
        "One randomized environment shared per generation, 500 µs only. "
        "Fixed scenarios apply only to evaluation of one population mean per family. "
        f"Evaluation = {len(KINDS)} families × {len(plan['checkpoints'])} checkpoints "
        f"{plan['checkpoints']} × {plan['scenarios']} scenarios × 2 leads × 2 timesteps "
        f"(500 and 250 µs) = {checks} episodes. "
        f"Total = {training} + {checks} = {training + checks} episodes including all checks."
    )


METRICS = ("score","forward","drift","yaw","tilt","closure","overrun","min_V","work_J",
           "slip_mm","min_cycle","left_ms","right_ms","centre_ms","strike","cut","fall","settled","pass")
HEADER = ("id","kind","generation","split","index","side","step","cycles","env","z",*METRICS)


def verify_manifest(receipt):
    require(re.fullmatch("[a-f0-9]{64}", receipt["manifest"]))


def summarize(plan, table):
    total = count(plan)
    rows = csv.DictReader(io.StringIO(table), strict=True)
    require(tuple(rows.fieldnames) == HEADER)
    cycles = 12 if plan == FULL else 3
    pairs = 2 * plan["scenarios"]
    checks = {}
    num = 0
    for gen, kind in itertools.product(plan["checkpoints"], KINDS):
        stats = dict(generation=gen, left_pairs=0, right_pairs=0, disagreement=0,
                     falls=0, strikes=0, cutoffs=0, settled=0)
        policy = None
        good = []
        for idx, side in itertools.product(range(plan["scenarios"]), (0,1)):
            pair = []
            for step in (500,250):
                row = next(rows, None)
                num += 1
                ident = gen * 8 * plan["population"] + num
                expected = [ident,kind,gen,"holdout",idx,side,step,cycles,canonical(TESTS[idx]).decode()]
                require(row and None not in row and list(row.values())[:9] == list(map(str,expected)))
                z = json.loads(row["z"])
                require(type(z) is list and len(z)==9 and all(
                    type(v) in (float,int) and math.isfinite(v) and (gen or v==0) for v in z))
                require(policy is None or policy == z)
                policy = z
                r = {k:float(row[k]) for k in METRICS}
                require(all(map(math.isfinite,r.values())))
                require(all(row[k] in ("0","1") for k in METRICS[-5:]))
                require(all(r[k]>=0 for k in ("tilt","closure","overrun","slip_mm","left_ms","right_ms","centre_ms")))
                require(not r["settled"] or not (r["strike"] or r["fall"] or r["cut"]))
                # Allow equality on rounded, strictly tested boundaries.
                require(not r["pass"] or (r["settled"] and r["forward"]>=10 and r["min_cycle"]>=0
                        and abs(r["drift"])<=10 and abs(r["yaw"])<=10 and r["closure"]<=.1
                        and r["overrun"]<=.25 and r["tilt"]<=45))
                for key, field in zip(("falls","strikes","cutoffs","settled"),METRICS[-5:-1]):
                    stats[key] += int(r[field])
                pair.append(r)
            stats["disagreement"] += pair[0]["pass"] != pair[1]["pass"]
            if all(r["pass"] for r in pair):
                stats[("left_pairs","right_pairs")[side]] += 1
                good.extend(pair)
        if good:
            stats.update(min_forward_mm=min(r["forward"] for r in good),
                         max_slip_mm=max(r["slip_mm"] for r in good),
                         min_centre_ms=min(r["centre_ms"] for r in good))
        checks.setdefault(kind,[]).append(stats)
    require(next(rows,None) is None)
    return dict(cases=total, training=total-num, holdout=num, cycles_per_check=cycles,
                pairs_per_family_per_checkpoint=pairs, by_family=checks,
                units="Counts of falls, strikes, cutoffs and settled are individual checks. "
                      "Disagreement counts pairs split on candidate. Distance, slip and cumulative "
                      "centre duration extrema only cover paired passes. Side is commanded lead.")


def highlights(stats):
    return dict(training=stats["training"],holdout=stats["holdout"],
                paired_passes_by_checkpoint={k:[s["left_pairs"]+s["right_pairs"] for s in checks]
                                            for k,checks in stats["by_family"].items()})
