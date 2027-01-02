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

NAME = "Mira Gen 2 active slides PO-0007"
ORDER = "PO-0007"
DESCRIPTION = "two Gorilla CMA-ES populations and paired comparisons to three frozen RUN69 controllers"
CONTROL = Path("/run/refactory-stroke")
TTL = 44100
LIMIT = 43200
WORKER = "8678bf1365ecda1fae38093af4fbb56341ddc281fe5de44dd138d1da769fa81e"
EXTRA = (
    " PO-0007 simulation only. Drive and Pulse are synchronized Gorilla variants. "
    "Compare paired gait and useful passes by horizon against unchanged Gorilla40, Gorilla50 "
    "and Rocker50 from RUN69. Both steps must pass. Gait needs forward >=10 mm, every cycle "
    "positive, drift and yaw <=10 mm and 10 deg absolute, closure <.1 mm, overrun <.25 mm, "
    "settled, no strike, cutoff or fall. Useful also needs both slides >=3 mm excursion, "
    "centre rise >=2 mm and >=10 ms sampled outer clearance >=.1 mm on centre support "
    "every cycle. Discuss slip, load peaks, step disagreement and regressions. "
    "Do not infer sustained flight, hardware readiness or success probabilities.")
ACTIVE = ("Drive", "Pulse")
KINDS = (*ACTIVE, "Gorilla40", "Gorilla50", "Rocker50")
FULL = dict(seed=7007, generations=124, population=50, checkpoints=[0,25,62,100,124], scenarios=4)
PILOT = dict(seed=7007, generations=6, population=6, checkpoints=[0,2,4,6], scenarios=1)
# RUN69 cases.csv d0e8a559566cf00c849e43b7aad6c65132bc68ec79d551d84410dbbdbf26b004
SEEDS = {'Gorilla40': [2.3640567538275543, -4.352039873975306, -1.0888892220270838, -0.31047784751082985, 1.0741223988162796, 2.341401944049972, 0.09292929071413583, -1.348549020751023, -1.4781787131574684], 'Rocker50': [0.5567349425170466, -0.7679117239727313, 0.5816055225258132, -1.1050615209973556, -1.1943307407825627, 1.904159080298929, 2.597453136737808, 2.462345911852917, 0.5591720320363059], 'Gorilla50': [2.59695063976481, -5.236871888345225, -0.8628060786847858, -0.3644105789196681, 0.4933104954988726, 2.533629751416585, -0.22900141057563056, -1.6300031207504457, -1.8455074918302798]}
# Voltage, friction, mass, play, drag, cross slope in degrees, centre pad shim in mm.
TESTS = ((7.4,.85,1.,1.,1.,0.,0.), (6.4,.65,1.04,1.25,1.2,.5,-.2),
         (8.4,1.05,.96,.8,.85,-.5,.2), (7.,1.1,1.05,.75,1.25,0.,-.3))


def horizon(plan, gen):
    if plan == PILOT:
        return 3
    return 50 if gen == 124 else 25 if gen == 100 else 12


def allocation(plan):
    if canonical(plan) not in (canonical(FULL),canonical(PILOT)):
        raise ValueError("Expected pinned campaign")
    return 8*plan["generations"]*plan["population"], 20*len(plan["checkpoints"])*plan["scenarios"]


def count(plan):
    return sum(allocation(plan))


def decision_plan(plan):
    training, checks = allocation(plan)
    return (
        f"Seed {plan['seed']}. Two separate episode sets. "
        f"Training = 2 Gorilla populations × {plan['generations']} generations × "
        f"{plan['population']} individuals including incumbent × 2 randomized environments "
        f"× 2 leads at 500 µs = {training}. Fixed scenarios apply only to evaluation. "
        f"Evaluation = 5 controllers (2 means and 3 frozen references) × "
        f"{len(plan['checkpoints'])} checkpoints {plan['checkpoints']} × "
        f"{plan['scenarios']} fixed environments × 2 leads × 2 timesteps (500 and 250 µs) = {checks}. "
        f"Total = {training} + {checks} = {training + checks} episodes, all tests included."
    )


METRICS = ("score","forward","drift","yaw","tilt","closure","overrun","min_V","work_J",
           "slip_mm","min_cycle","left_ms","right_ms","centre_ms","stroke_mm","rise_mm","gap_mm","support_ms","peak_N","useful","strike","cut","fall","settled","pass")
HEADER = ("id","kind","generation","split","index","side","step","cycles","env","z",*METRICS)


def verify_manifest(receipt):
    require(re.fullmatch("[a-f0-9]{64}", receipt["manifest"]))


def summarize(plan, table):
    total = count(plan)
    rows = csv.DictReader(io.StringIO(table), strict=True)
    require(tuple(rows.fieldnames) == HEADER)
    pairs = 2 * plan["scenarios"]
    checks = {}
    num = 0
    for gen, kind in itertools.product(plan["checkpoints"], KINDS):
        cycles = horizon(plan, gen)
        stats = dict(generation=gen, cycles=cycles, useful_pairs=0, useful_splits=0, left_pairs=0, right_pairs=0, disagreement=0,
                     falls=0, strikes=0, cutoffs=0, settled=0)
        policy = None
        good = []
        measures = []
        for idx, side in itertools.product(range(plan["scenarios"]), (0,1)):
            pair = []
            for step in (500,250):
                row = next(rows, None)
                num += 1
                ident = gen * 8 * plan["population"] + num
                expected = [ident,kind,gen,"holdout",idx,side,step,cycles,canonical(TESTS[idx]).decode()]
                require(row and None not in row and list(row.values())[:9] == list(map(str,expected)))
                z = json.loads(row["z"])
                require(type(z) is list and len(z)==(11 if kind in ACTIVE else 9) and all(
                    type(v) in (float,int) and math.isfinite(v) and (kind in SEEDS or gen or v==0) for v in z))
                require(policy is None or policy == z)
                require(kind not in SEEDS or z == SEEDS[kind])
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
                require(r["useful"] in (0,1))
                require(not r["useful"] or (r["pass"] and r["stroke_mm"]>=3 and
                        r["rise_mm"]>=2 and r["gap_mm"]>=.1 and r["support_ms"]>=10))
                require(all(r[k]>=0 for k in ("stroke_mm","rise_mm","gap_mm","support_ms","peak_N")))
                pair.append(r)
                measures.append(r)
            stats["useful_pairs"] += int(all(r["useful"] for r in pair))
            stats["useful_splits"] += pair[0]["useful"] != pair[1]["useful"]
            stats["disagreement"] += pair[0]["pass"] != pair[1]["pass"]
            if all(r["pass"] for r in pair):
                stats[("left_pairs","right_pairs")[side]] += 1
                good.extend(pair)
        stats["max_peak_N"] = max(r["peak_N"] for r in measures)
        if good:
            for field in ("forward","stroke_mm","rise_mm","gap_mm","support_ms"):
                stats["min_"+field] = min(r[field] for r in good)
            stats["max_slip_ratio"] = round(max(r["slip_mm"]/r["forward"] for r in good),4)
        checks.setdefault(kind,[]).append(stats)
    require(next(rows,None) is None)
    return dict(cases=total, training=total-num, holdout=num,
                pairs_per_controller_per_checkpoint=pairs, by_controller=checks,
                units="Lead counts and disagreement use gait passes. Useful splits count "
                      "useful disagreements. Falls, strikes, cutoff and settled count individual "
                      "checks. Peak vertical N covers all. Minima and max weighted slip per forward "
                      "mm cover gait pairs only. Forward in mm. Travel and clearance use 5 ms samples.")


def highlights(stats):
    def timeline(field):
        return {k:[field(s) for s in checks] for k,checks in stats["by_controller"].items()}
    return dict(training=stats["training"],holdout=stats["holdout"],
                paired_passes_by_checkpoint=timeline(lambda s:s["left_pairs"]+s["right_pairs"]),
                useful_pairs=timeline(lambda s:s["useful_pairs"]))
