"""One operator-selected Job can run a fixed, headless experiment."""

import asyncio
import hashlib
import json
import math
import re
from pathlib import Path
import sys
import time

from embodied_runtime.cognition import CognitionToolDefinition
from . import adaptive
from . import tarsbox as gait
from .resources import Limits, Monitor, Refusal

INSPECT = CognitionToolDefinition(
    name="inspect_gait_candidates",
    description=("Read one recorded simulation search by numeric Run ID. Compare training ranks, "
                 "parameters, falls and per-friction results for sampled and reference controllers. "
                 "No new simulation. Check the strategy for nominal evaluation coverage."),
    parameters={"type": "object", "additionalProperties": False, "required": ["run_id"],
                "properties": {"run_id": {"type": "integer", "minimum": 1}}},
)


def candidate_evidence(store, run_id, *, job_id=None):
    if type(run_id) is not int or not 1 <= run_id < 2**63:
        raise ValueError("expected a positive Run ID")
    if job_id is None:
        run = store.get_run(run_id)
        if run is None:
            return dict(status="unavailable", run_id=run_id)
        job_id = run.job_id
    for entry in store.simulation_history(job_id, run_id=run_id, include_controllers=True):
        outcome = entry["outcome"]
        if outcome["status"] != "completed":
            continue
        plan = entry["plan"]
        if "controllers" not in outcome:
            return dict(status="unavailable", run_id=run_id,
                        reason="replay" if not plan["candidates"] else "no recorded candidate evidence")
        return dict(status="ok", job_id=job_id, run_id=run_id, attempt=entry["attempt"],
                    simulation_only=True, seed=plan["seed"], experiment_key=plan["experiment_key"],
                    model=plan["model"], engine=plan["engine"],
                    scoring=("Matched comparison by worst upright score. Check each friction."
                             if plan.get("strategy") in ("compare", "validate") else
                             "Training rank uses worst upright score. Fall elapsed_s is detection time."),
                    strategy=plan.get("strategy", "explore"), sources=plan.get("sources", []),
                    **{k: outcome[k] for k in ("controllers", "candidate_summary", "evaluation", "improved",
                                               "parent_evaluation", "child_beats_parent",
                                               "beats_references_everywhere") if k in outcome})
    return dict(status="unavailable", run_id=run_id)


TOOL = CognitionToolDefinition(
    name="simulate_gait",
    description=("Run one CPU-only TARSBox padded gait experiment per JobRun. "
                 f"Use 0 for baseline and idle replay or 1-{gait.MAX_CANDIDATES} for search. "
                 f"Seed only generates candidates. Replay ignores it. Evaluation friction is fixed "
                 f"at {gait.NOMINAL}. For protocol details use inspect_capability_catalog. "
                 "Declare a testable hypothesis, success criterion and rationale for seed/count or repeat. "
                 "Use intent replicate to deliberately repeat completed inputs. The runtime saves the result in this Job's Workspace. No hardware control. "
                 "This is simulated evidence only. Report unchanged or fallen outcomes honestly."),
    parameters={"type": "object", "additionalProperties": False,
                "properties": {"intent": {"type": "string", "enum": ["explore", "replicate"]},
                               "hypothesis": {"type": "string", "maxLength": 200},
                               "success_criterion": {"type": "string", "maxLength": 200},
                               "rationale": {"type": "string", "maxLength": 200},
                               "candidates": {"type": "integer", "minimum": 0, "maximum": gait.MAX_CANDIDATES},
                               "seed": {"type": "integer", "minimum": 0, "maximum": gait.MAX_SEED}},
                "required": ["intent", "hypothesis", "success_criterion", "rationale", "candidates", "seed"]},
)


ADAPTIVE_TOOL = CognitionToolDefinition(
    name=TOOL.name,
    description=(
        "One simulation only. Use '-' for unused source and challenger. Explore: both '-', "
        "0 candidates replays references, 1-12 samples globally. Refine: source 'baseline' or "
        "'RUN42/candidate_1' from a completed same-Job search upright at both training frictions, "
        "1-4 local candidates and challenger '-'. Validate: source RUN/controller, challenger '-', "
        "0 candidates, seed 0. Compare: two distinct RUN/controller references, 0 candidates, seed 0. "
        "Use inspect_gait_candidates for IDs. Only intentional repeats use intent replicate. "
        "Check scores follow check_friction order, null means fall. A best worst-case score "
        "can still lose at one friction. No deployment."),
    parameters=dict(TOOL.parameters, properties={
        **TOOL.parameters["properties"],
        "strategy": {"type": "string", "enum": ["explore", "refine", "validate", "compare"]},
        "source": {"type": "string", "maxLength": 40},
        "challenger": {"type": "string", "maxLength": 40},
    }, required=[*TOOL.parameters["required"], "strategy", "source", "challenger"]),
)


def adaptive_protocol():
    digest = hashlib.sha256(protocol_id().encode())
    digest.update(Path(adaptive.__file__).read_bytes())
    return digest.hexdigest()


def _resolve_source(store, job_id, run_id, selector):
    if selector == "baseline":
        return dict(zip(gait.RANGES, gait.BASELINE, strict=True))
    match = re.fullmatch(r"RUN([1-9][0-9]{0,18})/(candidate_[1-9][0-9]?)", selector)
    if not match or int(match[1]) >= run_id:
        raise ValueError("expected earlier candidate")
    evidence = candidate_evidence(store, int(match[1]), job_id=job_id)
    if (evidence["status"] != "ok" or evidence["engine"] != gait.ENGINE_VERSION
            or evidence["model"] != gait.MODEL_NAME
            or evidence["experiment_key"].split(":")[0] not in (protocol_id(), adaptive_protocol())):
        raise ValueError("source unavailable or incompatible")
    for row in evidence["controllers"]:
        if row["controller"] != match[2]:
            continue
        trials = row["trials"]
        if (tuple(t["friction"] for t in trials) != gait.TRAINING
                or any(t["fallen"] is not False for t in trials)):
            raise ValueError("source must be upright on both training surfaces")
        return dict(zip(gait.RANGES, adaptive.parameters(row["parameters"]), strict=True))
    raise ValueError("candidate unavailable")


def adaptive_plan(store, job_id, run_id, *, strategy, source, challenger, **args):
    plan = experiment_plan(**args)
    count, seed = plan["candidates"], plan["seed"]
    if strategy == "explore" and source == challenger == "-":
        return dict(plan, strategy=strategy)
    if strategy == "refine" and 1 <= count <= adaptive.MAX_LOCAL and challenger == "-":
        selectors = [source]
    elif strategy in ("validate", "compare") and count == seed == 0 and source != "baseline":
        if (strategy == "compare") != (challenger != "-") or challenger == "baseline":
            raise ValueError("invalid challenger")
        selectors = [source] if strategy == "validate" else [source, challenger]
    else:
        raise ValueError("invalid adaptive experiment")
    parents = [_resolve_source(store, job_id, run_id, selector) for selector in selectors]
    if len(parents) == 2 and parents[0] == parents[1]:
        raise ValueError("comparison requires distinct controllers")
    # Reusing identical vectors under different labels does not create a new experiment.
    vectors = sorted(adaptive.parameters(p) for p in parents)
    digest = hashlib.sha256(json.dumps(vectors, allow_nan=False).encode()).hexdigest()
    key = f"{adaptive_protocol()}:{gait.ENGINE_VERSION}:{strategy}:{count}:{seed}:{digest}"
    return dict(plan, strategy=strategy, sources=selectors, parent_parameters=parents,
                experiment_key=key)


def validate(candidates, seed):
    if type(candidates) is not int or not 0 <= candidates <= gait.MAX_CANDIDATES:
        raise ValueError(f"candidates must be an integer from 0 to {gait.MAX_CANDIDATES}")
    if type(seed) is not int or not 0 <= seed <= gait.MAX_SEED:
        raise ValueError(f"seed must be an integer from 0 to {gait.MAX_SEED}")


def protocol_id():
    # Include the worker (pads, controller, scoring, sampling) and the base XML.
    digest = hashlib.sha256(Path(gait.__file__).read_bytes())
    digest.update(gait.MODEL.read_bytes())
    return digest.hexdigest()


def experiment_plan(candidates, seed, intent, hypothesis, success_criterion, rationale):
    validate(candidates, seed)
    if intent not in ("explore", "replicate"):
        raise ValueError("invalid intent")
    for text in (hypothesis, success_criterion, rationale):
        if not isinstance(text, str) or not text.strip() or len(text) > 200 or not text.isprintable():
            raise ValueError("use 1–200 printable characters per research field")
    protocol = protocol_id()
    key = f"{protocol}:{gait.ENGINE_VERSION}:{candidates}:{seed if candidates else 'unused'}"
    return dict(model=gait.MODEL_NAME, engine=gait.ENGINE_VERSION, experiment_key=key,
                candidates=candidates, seed=seed, intent=intent, hypothesis=hypothesis,
                success_criterion=success_criterion, rationale=rationale)


async def benchmark(candidates=0, seed=7, *, timeout=None, limits=None, parents=None):
    validate(candidates, seed)
    if sys.platform != "linux":
        raise RuntimeError("the bounded simulation worker requires Linux")
    limits = limits or Limits.load()
    monitor = Monitor(limits)
    try:
        monitor.check()
        report = await _launch(candidates, seed, monitor, timeout, parents)
    finally:
        monitor.finish()
    monitor.peak("peak_rss_kib", report.get("peak_rss_kib"))
    report.update(monitor.data)
    return report


async def _launch(candidates, seed, monitor, timeout, parents=None):
    limits = monitor.limits
    script = "tarsbox.py" if parents is None else "adaptive.py"
    extra = [] if parents is None else [json.dumps(parents, allow_nan=False)]
    start = time.monotonic()
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-I", str(Path(__file__).with_name(script)),
            str(candidates), str(seed), str(limits.cpu_s), str(limits.address_mib), *extra,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"},
        )
    except OSError:
        raise Refusal("worker launch failed", "launch", monitor.data) from None
    lag = 0.0
    try:
        async with asyncio.timeout(limits.wall_s if timeout is None else timeout):
            while process.returncode is None:
                monitor.check(process.pid)
                tick = time.monotonic()
                await asyncio.sleep(0.05)
                lag = max(lag, time.monotonic() - tick - 0.05)
            output, _ = await process.communicate()
    except TimeoutError:
        raise Refusal("simulation wall time exceeded", "running", monitor.data) from None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
        monitor.data["wall_s"] = round(time.monotonic() - start, 4)
    if process.returncode in (3, 4):
        raise Refusal("install the simulation extra with mujoco-core 4.0.1", "running", monitor.data)
    if process.returncode:
        raise Refusal(f"simulation worker stopped with code {process.returncode}", "running", monitor.data)
    wall = time.monotonic() - start
    try:
        report = json.loads(output)
        if (not isinstance(report, dict) or report.get("simulation_only") is not True
                or report.get("candidates") != candidates or report.get("seed") != seed
                or not math.isfinite(report["simulated_s"])):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Refusal("unexpected simulation result", "running", monitor.data) from None
    report.update(wall_s=round(wall, 4), realtime_factor=round(report["simulated_s"] / wall, 2),
                  max_loop_lag_ms=round(lag * 1000, 2))
    return report


JOB_NAME = "Tend to my motor skills"
ASSIGNMENT = (
    "Investigate the padded TARSBox gait in simulation only. If simulate_gait is unavailable, "
    "stop and report the missing capability. Review previous simulation reports in the Job "
    "Workspace when useful. Choose a seed and a small search budget (start with 4 candidates, "
    "or 0 for replay). Run simulate_gait once. Compare the winner with the saved gait and idle. "
    "Report measured resource use, falls, forward motion and lateral drift, cite the saved path, "
    "and propose one next experiment. A replay or no improvement is a valid result. "
    "Do not claim physical movement, activate a policy or schedule additional work."
)


def contract(*, offered_tool=None):
    """Describe the installed protocol without importing MuJoCo or starting a worker."""
    from dataclasses import asdict
    from importlib.metadata import PackageNotFoundError, version

    try:
        installed = version("mujoco-core")
    except PackageNotFoundError:
        installed = None
    try:
        limits = asdict(Limits.load())
    except ValueError:
        limits = None
    # Only the actual tool projection determines the current call schema.
    tool = offered_tool or TOOL
    adaptive_offer = offered_tool == ADAPTIVE_TOOL
    strategies = ADAPTIVE_TOOL.parameters["properties"]["strategy"]["enum"]
    details = dict(
        model=gait.MODEL_NAME, simulation_only=True, parameters=tool.parameters["properties"],
        supported_strategies=strategies,
        offered_protocol=("adaptive" if adaptive_offer else "standard" if offered_tool else None),
        offered_strategies=(strategies if adaptive_offer else ["explore"] if offered_tool else []),
        authorization="Standard grants cover global search and reference replay. "
                      "An adaptive manual or campaign JobRun also supports refine, validate and compare. "
                      "A campaign never grants execution in conversation. Check offered_here.",
        parameter_scope="Current schema when offered, otherwise standard reference only.",
        linux=sys.platform == "linux", required_core=gait.ENGINE_VERSION,
        installed_core_metadata=installed, limits=limits, limits_valid=limits is not None,
        readiness="Unverified. Package metadata does not prove a working engine or sufficient resources.",
        seed="Only samples new candidate parameters. No effect on replay, friction, resets or disturbances.",
        replay=dict(strategy="explore", candidates=0, rollouts=2, controllers=["saved baseline", "idle"],
                    training=False, seed_used=False),
        search=dict(strategy="explore", candidates="positive", training_friction=gait.TRAINING,
                    friction_selection="two fixed values, not a sampled interval",
                    evidence="inspect_gait_candidates reads one recorded search including rejected controllers.",
                    ranges=gait.RANGES, parameter_order=list(gait.RANGES),
                    selection="Include baseline and idle. Reject controllers that fall at either "
                              "training friction. Maximize the worse forward minus absolute lateral distance.",
                    training_falls="Number of controllers disqualified by at least one fall.",
                    rollouts="2 nominal references + 2 per controller including references + 1 winner"),
        evaluation=dict(scope="Nominal evaluation after search or refinement",
                        fixed_friction=gait.NOMINAL, command_s=gait.SECONDS, settle_s=gait.SETTLE,
                        control_hz=gait.HZ, stop_if_tilt_above_degrees=gait.FALL_DEGREES,
                        reset="Fresh simulation state each rollout. No randomized perturbations.",
                        improvement="A new candidate must stay upright and beat both references at nominal friction."),
        limitations="No friction override, custom controller input, physical motion or agent changes to daily budgets.",
    )
    details["adaptive"] = dict(
        required=ADAPTIVE_TOOL.parameters["required"],
        validate_fields_example=dict(strategy="validate", source="RUN42/candidate_1",
                              challenger="-", candidates=0, seed=0),
        usage=ADAPTIVE_TOOL.description, radius_fraction=adaptive.RADIUS,
        refine="Random local offsets per axis, clipped sampling intervals, wrapped phase. "
               "Include the parent and both references. Evaluate parent and winner at nominal.",
        checks=adaptive.CHECKS,
        comparison="Validate one or compare two exact retained candidates against saved baseline and idle "
                   "at all three fixed checks. No custom parameters or friction overrides needed. "
                   "Both require compatible same-Job candidates upright on both training surfaces. "
                   "Rank by worst score across checks, excluding falls. Repeated checks are deterministic.")
    return details
