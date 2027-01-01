"""Exercise the restricted route inside an actual manual JobRun."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, JobRunStatus, SQLiteJobStore, motor_order
from embodied_runtime.jobs.model import JobTarget
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


class MotorJob(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.backend = ScriptedBackend()
        self.backend.respond = AsyncMock(return_value='{"decline":"hold"}')
        self.app = RobotApplication(
            RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True), cognition_backend=self.backend,
            platform_provider=Platform(), job_store=SQLiteJobStore(root / "jobs.db"),
            job_workspace_store=FilesystemJobWorkspaceStore(root / "workspaces"))
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)
        self.app.jobs.create_job(motor_order.NAME, target=JobTarget("agent", "cog"))
        self.current = self.app.start_job_run(1)
        self.link = self.enterContext(patch.object(motor_order, "exchange"))

    async def test_no_grant_no_ordinary_tools(self):
        with patch.object(motor_order, "load", side_effect=FileNotFoundError):
            await self.app.work_job_run_once(self.current.run.id)
        run = self.app.jobs.get_run(self.current.run.id)
        self.assertEqual(run.status, JobRunStatus.FAILED)
        self.backend.respond.assert_not_called()
        self.link.assert_not_called()

    async def test_manual_decline(self):
        with patch.object(motor_order, "load", return_value={"action": "submit"}), \
                patch.object(motor_order.sys, "platform", "linux"):
            await self.app.work_job_run_once(self.current.run.id)
        run = self.app.jobs.get_run(self.current.run.id)
        self.assertEqual(run.status, JobRunStatus.FAILED)
        self.assertIn("hold", run.result_report)
        self.assertEqual(self.backend.respond.await_args.kwargs["tools"], ())
        self.link.assert_not_called()
