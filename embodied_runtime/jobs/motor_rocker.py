"""Verify the PO-0008 holdout table separately from the optimizer ledger."""
import csv
import io
import itertools
import json
import math
from pathlib import Path
import re

from .motor_envelope import require
from .software import canonical

NAME = "Mira Gen 2 Rocker speed PO-0008"
ORDER = "PO-0008"
DESCRIPTION = "bounded speed search across five Rocker populations and five frozen comparisons"
CONTROL = Path("/run/refactory-rocker")
TTL = 44100
LIMIT = 43200
WORKER = "06a3351b58a4fa1f60863bf020b86a05ab9f16b2c69d5c86dbd1cf1e27b300a6"
EXTRA = (
    " PO-0008 simulation only. Rank Classic, Stride, Momentum, Bound and Freeform by "
    "paired gait reliability first, then worst passing speed, slip, work and peak vertical reaction. "
    "Compare frozen RUN69 Rocker50, Gorilla40/50 and RUN70 Drive/Pulse. Report earliest strong checkpoint. "
    "A pair requires both timesteps. Require >=10 mm net, all cycles forward, <=10 mm drift, "
    "<=10 deg yaw, closure <0.1 mm, overrun <0.25 mm, settled, no strike, cutoff or fall. "
    "The auxiliary slide test is not required for speed. Distinguish commanded vs actual hip motion. "
    "Do not infer physical travel or hardware readiness.")
ACTIVE = ("Classic", "Stride", "Momentum", "Bound", "Freeform")
KINDS = (*ACTIVE, "Gorilla40", "Gorilla50", "Rocker50", "Drive", "Pulse")
FULL = dict(seed=8008, generations=123, population=20, checkpoints=[0,25,62,100,123], scenarios=4)
PILOT = dict(seed=8008, generations=2, population=4, checkpoints=[0,2], scenarios=1)
# Frozen RUN69 controls and RUN70 G124 means (cases.csv 290fd7b54776485454ae12cb898ea1639b2733f551cf2aa3980262e2d7e4c960).
SEEDS = {'Gorilla40': [2.3640567538275543, -4.352039873975306, -1.0888892220270838, -0.31047784751082985, 1.0741223988162796, 2.341401944049972, 0.09292929071413583, -1.348549020751023, -1.4781787131574684], 'Rocker50': [0.5567349425170466, -0.7679117239727313, 0.5816055225258132, -1.1050615209973556, -1.1943307407825627, 1.904159080298929, 2.597453136737808, 2.462345911852917, 0.5591720320363059], 'Gorilla50': [2.59695063976481, -5.236871888345225, -0.8628060786847858, -0.3644105789196681, 0.4933104954988726, 2.533629751416585, -0.22900141057563056, -1.6300031207504457, -1.8455074918302798], 'Drive': [4.191458181224915, 2.685237114781655, 5.639109657901589, -0.11495128610397758, 3.9994225008761664, 0.7440739582132944, -1.0838369514513495, 1.0268770477808133, -3.8118793007196423, 5.165720851075829, 0.5732310452775442], 'Pulse': [11.176725096723361, 6.18515786376067, 6.006935774480713, 0.12480833179090006, 1.3340910323967243, 0.604392981515804, -1.0277101774440534, -1.9644986585133597, -8.518488043073743, -0.717613271732872, 3.4642193583586915]}
# Voltage, friction, mass, play, drag, cross slope in degrees, centre pad shim in mm.
TESTS = ((7.4,.85,1.,1.,1.,0.,0.), (6.4,.65,1.04,1.25,1.2,.5,-.2),
         (8.4,1.05,.96,.8,.85,-.5,.2), (7.,1.1,1.05,.75,1.25,0.,-.3))


def horizon(plan, gen):
    if plan == PILOT:
        return 3
    return 50


def allocation(plan):
    if canonical(plan) not in (canonical(FULL),canonical(PILOT)):
        raise ValueError("Expected pinned campaign")
    return 20*plan["generations"]*plan["population"], 40*len(plan["checkpoints"])*plan["scenarios"]


def count(plan):
    return sum(allocation(plan))


def decision_plan(plan):
    training, checks = allocation(plan)
    return (
        f"Seed {plan['seed']}. Two separate episode sets. "
        f"Training = 5 Rocker populations × {plan['generations']} generations × "
        f"{plan['population']} individuals including incumbent × 2 randomized environments "
        f"× 2 leads at 500 µs = {training}. Fixed scenarios apply only to evaluation. "
        f"Evaluation = 10 controllers (5 means and 5 frozen references) × "
        f"{len(plan['checkpoints'])} checkpoints {plan['checkpoints']} × "
        f"{plan['scenarios']} fixed environments × 2 leads × 2 timesteps (500 and 250 µs) = {checks}. "
        f"Total = {training} + {checks} = {training + checks} episodes, all tests included."
    )


def dimensions(kind):
    return {"Classic":9, "Freeform":37}.get(kind, len(SEEDS[kind]) if kind in SEEDS else 11)


METRICS = ("score","forward","drift","yaw","tilt","closure","overrun","min_V","work_J",
           "slip_mm","min_cycle","left_ms","right_ms","centre_ms","stroke_mm","rise_mm","gap_mm","support_ms","peak_N","useful","speed_mm_s","hip_deg","command_deg","period_ms","strike","cut","fall","settled","pass")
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
                ident = gen * 20 * plan["population"] + num
                expected = [ident,kind,gen,"holdout",idx,side,step,cycles,canonical(TESTS[idx]).decode()]
                require(row and None not in row and list(row.values())[:9] == list(map(str,expected)))
                z = json.loads(row["z"])
                require(type(z) is list and len(z)==dimensions(kind) and all(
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
                period = r["period_ms"]
                require(400 <= period <= 1130 and period % 10 == 0)
                require(0 <= r["command_deg"] <= 180 and r["hip_deg"] >= 0 and r["work_J"] >= 0)
                duration = (cycles*period+1350)/1000
                expected_speed = 0 if r["cut"] or r["fall"] or r["strike"] else r["forward"]/duration
                require(abs(expected_speed-r["speed_mm_s"]) < 2e-6)
                pair.append(r)
                measures.append(r)
            stats["useful_pairs"] += int(all(r["useful"] for r in pair))
            stats["useful_splits"] += pair[0]["useful"] != pair[1]["useful"]
            stats["disagreement"] += pair[0]["pass"] != pair[1]["pass"]
            if all(r["pass"] for r in pair):
                stats[("left_pairs","right_pairs")[side]] += 1
                good.extend(pair)
        stats["max_peak_N"] = max(r["peak_N"] for r in measures)
        stats["max_hip_deg"] = max(r["hip_deg"] for r in measures)
        stats["max_command_deg"] = max(r["command_deg"] for r in measures)
        stats["speed_pairs"] = [sum(min(a["speed_mm_s"],b["speed_mm_s"]) >= threshold
            for a,b in zip(good[::2],good[1::2])) for threshold in (25,50,75,100)]
        if good:
            stats["max_J_per_m"] = round(max(1000*r["work_J"]/r["forward"] for r in good),3)
            stats["min_speed_mm_s"] = min(r["speed_mm_s"] for r in good)
            for field in ("forward","stroke_mm","rise_mm","gap_mm","support_ms"):
                stats["min_"+field] = min(r[field] for r in good)
            stats["max_slip_ratio"] = round(max(r["slip_mm"]/r["forward"] for r in good),4)
        checks.setdefault(kind,[]).append(stats)
    require(next(rows,None) is None)
    return dict(cases=total, training=total-num, holdout=num,
                pairs_per_controller_per_checkpoint=pairs, by_controller=checks,
                units="Speed pairs meet 25/50/75/100 mm/s including start and settle. Hip peaks across all trials here are sampled absolute degrees. Lead counts and disagreement use gait passes. Useful splits count "
                      "useful disagreements. Falls, strikes, cutoff and settled count individual "
                      "checks. Peak vertical N covers all. Minima and max weighted slip per forward "
                      "mm cover gait pairs only. Forward in mm. Travel and clearance use 5 ms samples.")


def highlights(stats):
    def timeline(field):
        return {k:[field(s) for s in checks] for k,checks in stats["by_controller"].items()}
    return dict(training=stats["training"],holdout=stats["holdout"],
                paired_passes_by_checkpoint=timeline(lambda s:s["left_pairs"]+s["right_pairs"]),
                min_pass_mm_s=timeline(lambda s:s.get("min_speed_mm_s")),
                final_speed_pairs_25_50_75_100={k:v[-1]["speed_pairs"] for k,v in stats["by_controller"].items()})
