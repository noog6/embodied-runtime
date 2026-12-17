"""One operator-selected Job can run a fixed, headless experiment."""

import asyncio
import json
import math
from pathlib import Path
import sys
import time

from embodied_runtime.cognition import CognitionToolDefinition

TOOL = CognitionToolDefinition(
    name="simulate_gait",
    description=("Run one CPU-only TARSBox padded gait experiment per JobRun. "
                 "Use 0 candidates for baseline and idle replay or 1-12 for a search. "
                 "The runtime saves the result in this Job's Workspace. No hardware control. "
                 "This is simulated evidence only. Report unchanged or fallen outcomes honestly."),
    parameters={"type": "object", "additionalProperties": False,
                "properties": {"candidates": {"type": "integer", "minimum": 0, "maximum": 12},
                               "seed": {"type": "integer", "minimum": 0, "maximum": 65535}},
                "required": ["candidates", "seed"]},
)


def temperature():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def check_resources():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:") and int(line.split()[1]) < 128 * 1024:
                raise RuntimeError("less than 128 MiB available")
    except OSError:
        pass
    value = temperature()
    if value is not None and value >= 75:
        raise RuntimeError("thermal zone 0 reached the experiment cutoff")
    return value


def validate(candidates, seed):
    if type(candidates) is not int or not 0 <= candidates <= 12:
        raise ValueError("candidates must be an integer from 0 to 12")
    if type(seed) is not int or not 0 <= seed <= 65535:
        raise ValueError("seed must be an integer from 0 to 65535")


async def benchmark(candidates=0, seed=7, *, timeout=90):
    validate(candidates, seed)
    if sys.platform != "linux":
        raise RuntimeError("the bounded simulation worker requires Linux")
    temperatures = [check_resources()]
    start = time.monotonic()
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-I", str(Path(__file__).with_name("tarsbox.py")),
        str(candidates), str(seed), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"},
    )
    lag = 0.0
    try:
        async with asyncio.timeout(timeout):
            while process.returncode is None:
                tick = time.monotonic()
                await asyncio.sleep(0.05)
                lag = max(lag, time.monotonic() - tick - 0.05)
                temperatures.append(check_resources())
            output, _ = await process.communicate()
    except TimeoutError:
        raise RuntimeError("simulation wall time exceeded") from None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode in (3, 4):
        raise RuntimeError("install the simulation extra with mujoco-core 4.0.1")
    if process.returncode:
        raise RuntimeError(f"simulation worker stopped with code {process.returncode}")
    wall = time.monotonic() - start
    report = json.loads(output)
    if (report.get("simulation_only") is not True or report.get("candidates") != candidates
            or report.get("seed") != seed or not math.isfinite(report["simulated_s"])):
        raise RuntimeError("unexpected simulation result")
    report.update(wall_s=round(wall, 4), realtime_factor=round(report["simulated_s"] / wall, 2),
                  max_loop_lag_ms=round(lag * 1000, 2),
                  peak_zone0_c=max((v for v in temperatures if v is not None), default=None))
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
