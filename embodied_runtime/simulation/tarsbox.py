"""Fixed Linux worker. Source and calibration are documented in docs/simulation.md."""

import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import time
from xml.etree import ElementTree as ET

MODEL = Path(__file__).with_name("tarsbox.xml")
BASELINE = [0.07145395408700492,1.0544978596622279,-2.9813658571690147,0.11229971321214591]
IDLE = [0.0] * 4
MODEL_NAME = "TARSBox v5 + 2 mm pads"
ENGINE_VERSION = "4.0.1"
MAX_CANDIDATES = 12
MAX_SEED = 65535
NOMINAL = 0.95
TRAINING = (0.80, 1.10)
SECONDS = 30
SETTLE = 1
HZ = 50
FALL_DEGREES = 45
RANGES = {"amplitude_rad": (0.04, 0.35), "frequency_hz": (0.4, 2.2),
          "phase_rad": (-math.pi, math.pi), "bias_rad": (-0.15, 0.15)}


def padded_model(mujoco, friction):
    root = ET.parse(MODEL).getroot()
    tub = root.find(".//body[@name='tub']")
    # Keep the initial floor clearance identical after adding the soles.
    tub.set("pos", "0 0 0.090")
    for name, y in (("left", 0.020), ("right", -0.020)):
        leg = tub.find(f"body[@name='{name}']")
        ET.SubElement(leg, "geom", name=f"{name}_pad", type="box",
                      pos=f"-0.137 {y} 0", size="0.001 0.019 0.021",
                      friction=f"{friction} 0.005 0.0001")
    return mujoco.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def rollout(mujoco, model, params):
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    tub = model.body("tub").id
    amp, hz, phase, bias = params
    for tick in range((SECONDS + SETTLE) * HZ):
        t = tick / HZ
        envelope = max(0, min(1, t / 0.5, (SECONDS - t) / 0.5))
        angle = 2 * math.pi * hz * t
        data.ctrl[:] = [envelope * (bias + amp * math.sin(angle + offset))
                        for offset in (0, phase)]
        mujoco.mj_step(model, data, nstep=10)
        fallen = data.xmat[tub, 6] < math.cos(math.radians(FALL_DEGREES))
        if fallen:
            break
    if any(data.warning.number) or not math.isclose(data.time, (tick + 1) / HZ):
        raise ValueError("unstable rollout")
    x, y = map(float, data.qpos[:2])
    return dict(forward_m=x, lateral_m=y, fallen=bool(fallen),
                elapsed_s=round(data.time, 3), score=x - abs(y) - int(fallen))


def experiment(mujoco, count, seed):
    nominal = padded_model(mujoco, NOMINAL)
    elapsed = 0.0
    trials = 0

    def run(model, params):
        nonlocal elapsed, trials
        result = rollout(mujoco, model, params)
        elapsed += result["elapsed_s"]
        trials += 1
        return result

    report = dict(simulation_only=True, model=MODEL_NAME,
                  xml_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),
                  mujoco=mujoco.__version__, seed=seed, candidates=count, nominal_friction=NOMINAL,
                  baseline_params=BASELINE, baseline=run(nominal, BASELINE),
                  idle=run(nominal, IDLE))
    if count:
        models = [padded_model(mujoco, mu) for mu in TRAINING]
        rng = random.Random(seed)
        candidates = [BASELINE, IDLE]
        for _ in range(count):
            candidates.append([rng.uniform(*bounds) for bounds in RANGES.values()])

        training = [[run(model, params) for model in models] for params in candidates]
        scores = [-math.inf if any(r["fallen"] for r in runs) else min(r["score"] for r in runs)
                  for runs in training]
        best = max(range(len(scores)), key=scores.__getitem__)
        if not math.isfinite(scores[best]):
            raise ValueError("all candidates fell")
        # Stable ordering preserves the original first-maximum tie break.
        eligible = sorted((i for i, score in enumerate(scores) if math.isfinite(score)),
                          key=scores.__getitem__, reverse=True)
        ranks = {i: rank for rank, i in enumerate(eligible, 1)}
        rows = []
        for i, runs in enumerate(training):
            if i not in ranks:
                reason = "training_fall"
            elif i == best:
                reason = "selected"
            elif scores[i] == scores[best]:
                reason = "lost_tie_break"
            else:
                reason = "lower_training_score"
            rows.append(dict(
                controller=("baseline" if i == 0 else "idle" if i == 1 else f"candidate_{i-1}"),
                parameters=dict(zip(RANGES, candidates[i], strict=True)),
                trials=[dict(friction=mu, **trial) for mu, trial in zip(TRAINING, runs, strict=True)],
                training_score=scores[i] if i in ranks else None,
                rank=ranks.get(i), selection=reason,
            ))
        report["controllers"] = rows
        upright = [scores[i] for i in eligible if i >= 2]
        report["candidate_summary"] = dict(
            sampled=count, upright_both=len(upright), disqualified=count - len(upright),
            falls_by_friction=[dict(friction=mu, count=sum(runs[j]["fallen"] for runs in training[2:]))
                               for j, mu in enumerate(TRAINING)],
            min_score=min(upright, default=None), max_score=max(upright, default=None),
            mean_score=sum(upright) / len(upright) if upright else None,
            selected=rows[best]["controller"],
        )
        result = run(nominal, candidates[best])
        report["training_falls"] = scores.count(-math.inf)
        report["training_friction"] = list(TRAINING)
        report.update(winner=("baseline" if best == 0 else "idle" if best == 1 else "candidate"),
                      params=candidates[best], training_score=scores[best], evaluation=result,
                      improved=best >= 2 and not result["fallen"] and
                      result["score"] > max(report["baseline"]["score"], report["idle"]["score"]))
    return dict(report, rollouts=trials, simulated_s=round(elapsed, 3))


if __name__ == "__main__":
    import resource

    started = time.monotonic()
    count, seed, cpu, address = map(int, sys.argv[1:])
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (address * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.nice(10)
    if not (0 <= count <= MAX_CANDIDATES and 0 <= seed <= MAX_SEED):
        sys.exit(2)
    try:
        import mujoco
    except ImportError:
        sys.exit(3)
    if mujoco.__version__ != ENGINE_VERSION:
        sys.exit(4)
    report = experiment(mujoco, count, seed)
    # Read at exit as the parent may miss the last sample on a fast replay.
    peak = None
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                peak = int(line.split()[1])
    except (OSError, IndexError, ValueError):
        pass
    report.update(worker_s=round(time.monotonic() - started, 4),
                  cpu_s=round(time.process_time(), 4),
                  peak_rss_kib=peak)
    print(json.dumps(report, allow_nan=False))
