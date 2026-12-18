"""Bounded local gait search and matched checks using the original TARSBox physics."""

import json
import math
import os
from pathlib import Path
import random
import sys
import time


if __name__ == "__main__":
    # Python -I excludes the script directory. Load only our fixed sibling.
    import importlib.util
    spec = importlib.util.spec_from_file_location("tarsbox", Path(__file__).with_name("tarsbox.py"))
    gait = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gait)
else:
    from . import tarsbox as gait


CHECKS = (0.70, gait.NOMINAL, 1.20)
RADIUS = 0.05
MAX_LOCAL = 4


def parameters(mapping):
    if not isinstance(mapping, dict) or mapping.keys() != gait.RANGES.keys():
        raise ValueError("invalid parameter set")
    values = []
    for name, (low, high) in gait.RANGES.items():
        value = mapping[name]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError("out of range parameter")
        values.append(float(value))
    return values


def neighbours(parent, count, seed):
    rng = random.Random(seed)
    for _ in range(count):
        sample = []
        for value, (name, (low, high)) in zip(parent, gait.RANGES.items(), strict=True):
            radius = (high - low) * RADIUS
            if name == "phase_rad":
                sample.append((value + rng.uniform(-radius, radius) + math.pi) % math.tau - math.pi)
            else:
                sample.append(rng.uniform(max(low, value - radius), min(high, value + radius)))
        yield sample


def experiment(mujoco, count, seed, sources):
    if (type(count) is not int or not 0 <= count <= MAX_LOCAL
            or type(seed) is not int or not 0 <= seed <= gait.MAX_SEED
            or len(sources) not in ((1,) if count else (1, 2))):
        raise ValueError("invalid local experiment")
    parents = [parameters(p) for p in sources]
    mode = "refine" if count else "compare" if len(parents) == 2 else "validate"
    frictions = gait.TRAINING if count else CHECKS
    models = {mu: gait.padded_model(mujoco, mu) for mu in dict.fromkeys((*frictions, gait.NOMINAL))}
    trials = []

    def run(params, mu):
        result = gait.rollout(mujoco, models[mu], params)
        trials.append(result)
        return dict(friction=mu, **result)

    rows = []
    inputs = [("baseline", gait.BASELINE), ("idle", gait.IDLE)]
    parent_index = 0
    if parents[0] != gait.BASELINE:
        parent_index = len(inputs)
        inputs.append(("parent", parents[0]))
    if mode == "compare":
        inputs.append(("challenger", parents[1]))
    first_child = len(inputs)
    for i, child in enumerate(neighbours(parents[0], count, seed), 1):
        inputs.append((f"candidate_{i}", child))
    for name, params in inputs:
        results = [run(params, mu) for mu in frictions]
        score = None if any(r["fallen"] for r in results) else min(r["score"] for r in results)
        rows.append(dict(controller=name, parameters=dict(zip(gait.RANGES, params, strict=True)),
                         trials=results, training_score=score if count else None,
                         worst_score=score, rank=None, selection="fall"))
    ranked = sorted((r for r in rows if r["worst_score"] is not None),
                    key=lambda r: r["worst_score"], reverse=True)
    if not ranked:
        raise ValueError("all controllers fell")
    best = ranked[0]
    for rank, row in enumerate(ranked, 1):
        row.update(rank=rank, selection="selected" if rank == 1 else "lower_rank")

    def nominal(index):
        if count:
            return run(inputs[index][1], gait.NOMINAL)
        return rows[index]["trials"][CHECKS.index(gait.NOMINAL)]

    selected = rows.index(best)
    nominal_results = {i: nominal(i) for i in sorted({0, 1, parent_index, selected})}
    baseline, idle, parent = (nominal_results[i] for i in (0, 1, parent_index))
    evaluation = nominal_results[selected]
    improved = (selected >= 2 and not evaluation["fallen"]
                and evaluation["score"] > max(baseline["score"], idle["score"]))
    report = dict(simulation_only=True, model=gait.MODEL_NAME, mujoco=mujoco.__version__,
                  strategy=mode, candidates=count, seed=seed, nominal_friction=gait.NOMINAL,
                  controllers=rows, baseline=baseline, idle=idle, parent_evaluation=parent,
                  winner=best["controller"], params=inputs[selected][1], evaluation=evaluation,
                  improved=improved, rollouts=len(trials),
                  simulated_s=round(sum(r["elapsed_s"] for r in trials), 3),
                  candidate_summary=dict(sampled=count, selected=best["controller"],
                      upright_both=sum(r["rank"] is not None for r in rows[first_child:]) if count else None))
    if count:
        report["candidate_summary"]["disqualified"] = count - report["candidate_summary"]["upright_both"]
        report.update(training_friction=gait.TRAINING, training_score=best["training_score"],
                      training_falls=len(rows) - len(ranked),
                      child_beats_parent=selected >= first_child and not evaluation["fallen"]
                      and not parent["fallen"] and evaluation["score"] > parent["score"])
    else:
        # The worker's full controller rows live in the ledger. Keep the
        # per-surface tradeoffs visible in the smaller tool response too.
        scores = {row["controller"]: [None if t["fallen"] else t["score"] for t in row["trials"]]
                  for row in rows}
        report.update(check_friction=CHECKS, check_scores=scores, check_falls=len(rows) - len(ranked),
                      beats_references_everywhere=selected >= 2 and all(
                          r["score"] > max(b["score"], i["score"])
                          for r, b, i in zip(best["trials"], rows[0]["trials"],
                                             rows[1]["trials"], strict=True)))
    return report


if __name__ == "__main__":
    import resource
    started = time.monotonic()
    count, seed, cpu, address = map(int, sys.argv[1:5])
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (address * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.nice(10)
    try:
        import mujoco
    except ImportError:
        sys.exit(3)
    if mujoco.__version__ != gait.ENGINE_VERSION:
        sys.exit(4)
    report = experiment(mujoco, count, seed, json.loads(sys.argv[5]))
    report.update(worker_s=round(time.monotonic() - started, 4), cpu_s=round(time.process_time(), 4),
                  peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    print(json.dumps(report, allow_nan=False))
