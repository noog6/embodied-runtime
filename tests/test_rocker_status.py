"""Offline checks for the operator-only PO-0008 projection."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from embodied_runtime.app import RobotApplication
from embodied_runtime.jobs import motor_rocker as rocker, rocker_status as status


class Progress(unittest.TestCase):
    def setUp(self):
        self.grant = dict(job=21, run=73, task="t", action="submit", plan=rocker.FULL)
        self.sample = dict(job=21, run=73, task="t", done=200, start=1, changed=99,
                           sampled=101, cpu_pct=64, cpu_mC=None, disk_free_bytes=500)

    def test_grid_and_completion(self):
        self.assertEqual(status.phase(rocker.FULL, 159), ("evaluation", 0, None))
        self.assertEqual(status.phase(rocker.FULL, 160), ("training", 1, 0))
        self.assertEqual(status.phase(rocker.FULL, 10160), ("evaluation", 25, 0))
        self.assertEqual(status.phase(rocker.PILOT, 200), ("evaluation", 2, 0))
        for plan, total in ((rocker.PILOT,240), (rocker.FULL,50000)):
            r = status.summarize(dict(self.grant, plan=plan), dict(self.sample, done=total), 103)
            self.assertEqual(r["status"], "awaiting_result")
            self.assertEqual(r["remaining"], 0)
            self.assertIsNone(r["rough_linear_eta_s"])

    def test_rate_and_silence(self):
        result = status.summarize(self.grant, self.sample, 105)
        self.assertEqual(result["average_episodes_per_min"], 120)
        self.assertEqual(result["rough_linear_eta_s"], 24900)
        self.assertEqual(result["seconds_since_observed_change"], 6)
        for sampled, state in ((101,"stale"), (400,"quiet")):
            r = status.summarize(self.grant, dict(self.sample, sampled=sampled), 401)
            self.assertEqual(r["status"], state)
            self.assertIsNone(r["rough_linear_eta_s"])

    def test_invalid_samples(self):
        for edit in (dict(run=72),dict(task="other"),dict(job=2),dict(done=True),
                     dict(done=50001),dict(changed=102),dict(sampled=110),dict(cpu_pct="private")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                status.summarize(self.grant, dict(self.sample, **edit), 105)

    def test_limits(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"latest"
            p.write_bytes(b" " * 1025)
            with self.assertRaises(ValueError):
                status.read_sample(p)
            link = p.with_suffix(".link")
            link.symlink_to(p)
            with self.assertRaises(OSError):
                status.read_sample(link)

    def test_concurrent_contexts_and_revocation(self):
        def entry(run, name):
            return NS(job_id=run-52, run_id=run, task_id="t", active_work_task=object(),
                      binding=NS(job=NS(name=name)))
        app = NS(profile=NS(identifier="cog"), current_job_run=None,
                 options=NS(jobs_max_concurrent_work=4), job_work_slots_occupied=2,
                 job_work_slots_available=2, observability=NS(run_id="x"),
                 _aware_wall_clock=lambda:NS(isoformat=lambda:"now"),
                 _job_execution_contexts={73:entry(73,rocker.NAME),74:entry(74,"Other")})
        now = int(time.monotonic())
        sample = dict(self.sample, start=now-100, changed=now, sampled=now, private="secret")
        with patch.object(status.motor_envelope,"load",return_value=self.grant) as load, \
                patch.object(status,"read_sample",return_value=sample):
            result = RobotApplication._diagnostic_job_runtime(app)
            first, second = result["live_contexts"]
            self.assertEqual(first["rocker_observation"]["completed"], 200)
            self.assertNotIn("rocker_observation", second)
            self.assertNotIn("secret",json.dumps(result))
            self.assertIsNone(result["current_job"])
            load.side_effect = [self.grant, ValueError(), dict(self.grant,action="inspect")]
            self.assertEqual(status.snapshot(None), {"status":"unavailable"})
            self.assertEqual(status.snapshot(None), {"status":"historical_review"})
