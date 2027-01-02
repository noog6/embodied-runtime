"""Operator workflow tests using representative console replies and no service writes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from scripts import po0003 as p

TASK = "b43dd823-4b48-4e35-8e58-9ca2bdc64347"
SHOW = f"Job\n  name:          {p.NAME}\n  target:        agent:cog\n"
START = f"Started JOB20 as RUN71 with Task {TASK}."
JOBS = f"Jobs\n  JOB       STATE     LAST RUN\n  JOB20     enabled   RUN64   -    {p.NAME}\n"


class Commission(unittest.TestCase):
    def test_create_or_reuse(self):
        with patch.object(p, "console", side_effect=[f"Added JOB20: {p.NAME}.", SHOW, START]) as c:
            self.assertEqual(p.start("Jobs"), (20, 71, TASK))
            self.assertEqual(c.call_count, 3)
        with patch.object(p, "console", side_effect=[SHOW, START]) as c:
            self.assertEqual(p.start(JOBS), (20, 71, TASK))
            self.assertEqual(c.call_count, 2)

    def test_wrong_target(self):
        with patch.object(p, "console", return_value=SHOW.replace("agent:cog", "unassigned")) as c:
            with self.assertRaises(SystemExit):
                p.start(JOBS)
            c.assert_called_once()

    def test_busy_blocks_maintenance(self):
        with patch.object(p, "console", return_value=JOBS.replace("RUN64", "RUN64 (running)")):
            with self.assertRaises(SystemExit):
                p.idle()

    def test_readiness_as_cog(self):
        with patch.object(p, "host", create=True) as h, patch.object(p.subprocess, "run") as call:
            h.output.return_value = "refactory-worker:cog:660"
            call.return_value.returncode = 0
            p.arm(b"grant")
            self.assertEqual(call.call_args.args[0][0:5], ["sudo", "-u", "cog", "test", "-S"])
            self.assertEqual(h.output.call_args.args[:4], ("sudo", "-u", "cog", "stat"))

    def test_inspection_and_submit(self):
        self._submit(JOBS, SHOW, {"load_N_each": [0, 1]})

    def _submit(self, jobs, show, plan):
        for source in (None, 64):
            with self.subTest(source=source), TemporaryDirectory() as root, \
                    patch.object(p, "CONTROL", Path(root)), patch.object(p, "imports"), \
                    patch.dict(p.PINS, {"order.json": p.sha256(json.dumps(plan).encode()).hexdigest()}), \
                    patch.object(p, "host", create=True) as h, patch.object(p, "preflight"), \
                    patch.object(p, "console") as c, patch.object(p, "arm") as arm:
                h.run.return_value = json.dumps({"plan": plan} if source else plan).encode()
                h.output.return_value = p.PINS["sweep.py"] + " sweep.py"
                h.REV = "rev"
                arm.side_effect = lambda data: (Path(root)/"grant.json").write_bytes(data)
                c.side_effect = [jobs, "Current Job\n  none", show, START, "work",
                                 "Job result\n run: RUN71\n status: completed\n"]
                p.submit(None, source)
                g = json.loads(arm.call_args.args[0])
                self.assertEqual(g["order"], p.ORDER)
                self.assertEqual(g["action"], "inspect" if source else "submit")
                self.assertEqual((g["task"], g["source"], g["plan"]), (TASK, source or 71, plan))
                self.assertEqual([a.args[0] for a in c.call_args_list][-2:],
                                 ["job work RUN71", "job result RUN71"])
                h.run.assert_called_with("sudo", "unlink", Path(root)/"grant.json")

    def test_balance_profile(self):
        from embodied_runtime.jobs import motor_balance as b
        keys = "ORDER NAME MODULE UNIT DEST CONTROL DESCRIPTION PINS".split()
        with patch.multiple(p, **{k: getattr(p, k) for k in keys}):
            p.select_balance()
            self.assertEqual((p.ORDER, p.NAME, p.PINS["sweep.py"], p.CONTROL),
                             (b.ORDER, b.NAME, b.WORKER, b.CONTROL))
            self.assertIn(p.UNIT, p.PINS)
            self.assertEqual(p.MODULE, "motor_balance")
            show = SHOW.replace("mechanical envelope PO-0003", "balance PO-0004")
            with patch.object(p, "console", side_effect=[
                    f"Added JOB21: {p.NAME}.", show, START.replace("JOB20", "JOB21")]):
                self.assertEqual(p.start(JOBS), (21, 71, TASK))
            self._submit(JOBS.replace("mechanical envelope PO-0003", "balance PO-0004"), show,
                         dict(cranks_deg=[[0,0]], stance=["Left"], swing_deg=[0],
                              cut=[0], pack_V=[7.4], step_us=[500]))

    def test_dynamics_profile(self):
        from embodied_runtime.jobs import motor_dynamics as b
        keys = "ORDER NAME MODULE UNIT DEST CONTROL DESCRIPTION PINS".split()
        with patch.multiple(p, **{k: getattr(p, k) for k in keys}):
            p.select_dynamics()
            self.assertEqual((p.ORDER, p.NAME, p.PINS["sweep.py"], p.CONTROL),
                             (b.ORDER, b.NAME, b.WORKER, b.CONTROL))
            self.assertIn(p.UNIT, p.PINS)
            self.assertEqual(p.MODULE, "motor_dynamics")
            show = SHOW.replace("mechanical envelope PO-0003", "dynamic locomotion PO-0005")
            with patch.object(p, "console", side_effect=[
                    f"Added JOB21: {p.NAME}.", show, START.replace("JOB20", "JOB21")]):
                self.assertEqual(p.start(JOBS), (21, 71, TASK))
            self._submit(JOBS.replace("mechanical envelope PO-0003", "dynamic locomotion PO-0005"), show,
                         dict(strategy=["Penguin"], level=[1], lead=["Left"],
                              period_ms=[760], pack_V=[7.4], step_us=[500]))

    def test_console_conflict(self):
        with patch.object(p, "host", create=True), patch.object(p.subprocess, "run") as call:
            call.return_value.stdout = "Console: console already attached"
            with self.assertRaisesRegex(SystemExit, "quit"):
                p.idle()
