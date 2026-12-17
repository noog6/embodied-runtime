"""Offline Mira comparison. Use python -m scripts.measure_prompt_cache at repo root."""

import asyncio
from datetime import UTC, datetime, timedelta
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cli import parse_launch_arguments
from embodied_runtime.cognition.openai_responses import OpenAIResponsesBackend
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import JobRunStatus, SQLiteJobStore
from embodied_runtime.profile import load_profile


class OfflineResponses:
    """Two real runtime acquisitions per turn with synthetic provider decisions."""

    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=UTC)
        self.calls = iter((
            ("inspect_recent_job_results", '{"job_id":1,"limit":5}'),
            ("inspect_job_catalog", '{"job_id":1,"after_job_id":null}'),
            None,
        ) * 2)

    async def create(self, **request):
        decision = next(self.calls) if "tools" in request else None
        self.now += timedelta(seconds=5)
        output = []
        if decision:
            output.append(SimpleNamespace(type="function_call", name=decision[0],
                                          arguments=decision[1], call_id="offline"))
        return SimpleNamespace(id="offline", output=output, output_text="Offline example")


async def measure():
    config = Path(__file__).resolve().parents[1] / "config/mira-agentic.toml"
    _, args, _ = parse_launch_arguments(["--config", str(config)])
    responses = OfflineResponses()
    backend = OpenAIResponsesBackend(model=args.cognition_model,
                                     client=SimpleNamespace(responses=responses))
    with TemporaryDirectory() as folder:
        jobs = SQLiteJobStore(Path(folder) / "jobs.sqlite3")
        job = jobs.create_job("Example review", "Inspect five retained examples.")
        for i in range(5):
            run = jobs.create_run(job.id)
            jobs.transition_run(run.id, JobRunStatus.RUNNING)
            jobs.transition_run(run.id, JobRunStatus.COMPLETED,
                                outcome_summary=f"Review {i}", result_report="Example. " * 60)
        app = RobotApplication(
            load_profile("mira"), VirtualHardwareBackend(),
            ApplicationOptions(startup_prompt=args.startup_prompt, diagnostics_enabled=True),
            cognition_backend=backend, job_store=jobs, wall_clock=lambda: responses.now,
        )
        await app.start()
        try:
            for _ in range(2):
                await app.request_cognition("Compare the last five reviews with the assignment.")
        finally:
            await app.stop()


if __name__ == "__main__":
    os.environ["EMBODIED_CACHE_DIAGNOSTICS"] = "1"
    logging.basicConfig(format="%(message)s")
    logging.getLogger("embodied_runtime.cognition.cache_diagnostics").setLevel(logging.INFO)
    asyncio.run(measure())
