"""Bounded, advisory PO-0008 observations for operator diagnostics only."""
import json
import os
import stat
import time

from . import motor_envelope, motor_rocker


def read_sample(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
            raise ValueError("Invalid snapshot")
        return json.loads(f.read(1025))


def phase(plan, done):
    """Classify the next episode. A complete ledger still needs validation."""
    per_generation = 20 * plan["population"]
    per_check = 40 * plan["scenarios"]
    remaining = done
    last = None
    for gen in range(plan["generations"] + 1):
        if gen:
            if remaining < per_generation:
                return "training", gen, last
            remaining -= per_generation
        if gen in plan["checkpoints"]:
            if remaining < per_check:
                return "evaluation", gen, last
            remaining -= per_check
            last = gen
    return "awaiting_result", None, last


def summarize(grant, sample, now):
    if not isinstance(sample, dict):
        raise ValueError
    for key in ("job", "run", "task"):
        if type(sample[key]) is not type(grant[key]) or sample[key] != grant[key]:
            raise ValueError
    start, changed, sampled, done = (sample[k] for k in ("start", "changed", "sampled", "done"))
    plan = grant["plan"]
    total = motor_rocker.count(plan)
    if (any(type(v) is not int for v in (start, changed, sampled, done))
            or not 0 <= done <= total or not 0 <= start <= changed <= sampled <= now
            or now - start > motor_rocker.TTL):
        raise ValueError
    metrics = {}
    for key, maximum in (("cpu_pct", 100), ("cpu_mC", 150000), ("disk_free_bytes", 2**63-1)):
        value = sample[key]
        if value is not None and (type(value) is not int or not 0 <= value <= maximum):
            raise ValueError
        metrics[key] = value
    stage, generation, checkpoint = phase(plan, done)
    elapsed = sampled - start
    age = now - changed
    state = ("stale" if now - sampled > 30 else "awaiting_result" if done == total
             else "quiet" if age >= 300 else "starting" if not done else "observed")
    rate = done / elapsed if elapsed and done else None
    # Mixed horizons make extrapolation particularly misleading at the first holdout.
    eta = (round((total - done) / rate) if rate and state == "observed"
           and generation and elapsed >= 60 else None)
    return dict(source="worker_ledger_estimate", status=state, completed=done,
                total=total, remaining=total-done, phase=stage, generation=generation,
                last_completed_checkpoint=checkpoint, elapsed_at_sample_s=elapsed,
                sample_age_s=now-sampled, seconds_since_observed_change=age,
                average_episodes_per_min=round(rate*60, 2) if rate else None,
                rough_linear_eta_s=eta, host_at_sample=metrics)


def snapshot(current):
    try:
        grant = motor_envelope.load(current, motor_rocker)
        if grant["action"] != "submit":
            return {"status": "historical_review"}
        sample = read_sample(motor_rocker.CONTROL / "status/latest")
        result = summarize(grant, sample, int(time.monotonic()))
        if motor_envelope.load(current, motor_rocker) == grant:
            return result
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        pass
    return {"status": "unavailable"}
