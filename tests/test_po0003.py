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

    def test_export_outlives_grant(self):
        with patch.object(p, "host", create=True) as h:
            h.output.return_value = "po0008-run72.service loaded active running"
            with self.assertRaisesRegex(SystemExit, "po0008-run72"):
                p.preflight()
            h.run.assert_not_called()
            for order in (6, 7, 8):
                self.assertIn(f"po000{order}-run*.service", h.output.call_args.args)
            h.output.return_value = ""
            p.supervisors_idle()
            h.output.side_effect = OSError("systemctl unavailable")
            with self.assertRaises(OSError):
                p.supervisors_idle()

    def test_decline_or_late_supervisor_prevents_install(self):
        revision = "a" * 40
        paths = ("scripts/po0003.py", "embodied_runtime/jobs/rocker_status.py",
                 "embodied_runtime/app.py", "tests/test_rocker_status.py",
                 "tests/test_po0003.py", "docs/motor-order.md",
                 "embodied_runtime/jobs/supervision.py", "tests/test_supervision.py", "docs/jobs.md",
                 "embodied_runtime/jobs/notices.py", "embodied_runtime/jobs/motor_order.py",
                 "embodied_runtime/console.py",
                 "docs/responsibility-continuity.md", "docs/runtime-diagnostics.md")
        def git(command, *args):
            return {"branch": "main", "diff": "\n".join(paths),
                    "rev-parse": "b"*40}.get(command, "")
        for answer in ("NO", "DEPLOY"):
            with self.subTest(answer=answer), TemporaryDirectory() as d, \
                    patch.object(p, "host", create=True) as h, patch.object(p, "idle"), \
                    patch.object(p.tempfile, "mkdtemp", return_value=d), \
                    patch.object(p, "stage_worker"), patch.object(p, "install_worker") as install, \
                    patch("builtins.input", return_value=answer):
                supervisor = Path(d)/"new/src/scripts/finish_rocker.py"
                supervisor.parent.mkdir(parents=True)
                supervisor.write_bytes(Path(p.__file__).with_name("finish_rocker.py").read_bytes())
                h.git.side_effect = git
                h.run.return_value = Path(p.__file__).read_bytes()
                h.output.side_effect = ["", "", "po0008-run72.service loaded active running"]
                reason = "No installation" if answer == "NO" else "po0008-run72"
                with self.assertRaisesRegex(SystemExit, reason):
                    p.deploy(revision)
                install.assert_not_called()
                self.assertFalse(any("install" in c.args or "stop" in c.args
                                     for c in h.run.call_args_list))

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

    def test_training_handoff(self):
        from embodied_runtime.jobs import motor_training as b
        from scripts import finish_training as f
        keys = "ORDER NAME MODULE UNIT DEST CONTROL DESCRIPTION PINS".split()
        with patch.multiple(p, **{k:getattr(p,k) for k in keys}), patch.object(p,"host",create=True) as h, \
                patch.object(p,"idle"), patch.object(p,"start",return_value=(21,71,TASK)), \
                patch.object(p,"imports"), patch.object(p,"preflight"), patch.object(p,"arm") as arm, patch.object(p,"confirm_start"):
            p.select_training()
            self.assertEqual((p.NAME,p.CONTROL,p.PINS["sweep.py"]),(b.NAME,b.CONTROL,b.WORKER))
            self.assertEqual(p.sha256(Path(f.__file__).read_bytes()).hexdigest(),p.FINISH)
            h.REV = "a"*40
            h.output.side_effect = [b.WORKER,p.FINISH]
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/"plan"
                path.write_text(json.dumps(b.FULL))
                p.submit(str(path),None)
            raw, = arm.call_args.args
            self.assertEqual(json.loads(raw)["source"],71)
            call = h.run.call_args.args
            self.assertEqual(call[:2],("sudo","systemd-run"))
            self.assertIn(p.sha256(raw).hexdigest(),call)

    def test_supervisor(self):
        from scripts import finish_training as f
        with TemporaryDirectory() as tmp, patch.object(f,"GRANT",Path(tmp)/"grant"), \
                patch.object(f.pwd,"getpwuid",return_value=Mock(pw_name="operator")), \
                patch.object(f,"console") as console, patch.object(f,"child") as child, \
                patch.object(f.subprocess,"run") as stop:
            raw = json.dumps(dict(run=71,source=70,order="PO-0006",expires=p.time.time()+300)).encode()
            f.GRANT.write_bytes(raw)
            console.side_effect = [b"",b"run: RUN70\nstatus: completed\n",b"",b"run: RUN71\nstatus: completed\n"]
            with self.assertRaises(RuntimeError):
                f.main(p.sha256(raw).hexdigest(),"1000")
            stop.assert_not_called()
            f.main(p.sha256(raw).hexdigest(),"1000")
            self.assertFalse(f.GRANT.exists())
            self.assertEqual([a.args[0] for a in child.call_args_list],["operator","refactory-worker","operator"])
            self.assertEqual(child.call_args_list[1].args[1][-1],"70")

    def test_declined_listener(self):
        with patch.object(p,"host",create=True) as h, patch.object(p.os.path,"lexists",return_value=False):
            h.output.side_effect = ["order.sock","socket:refactory-worker:cog:660","active"]
            with self.assertRaises(SystemExit):
                p.retire_listener()
            h.run.assert_not_called()
            h.output.side_effect = ["order.sock","socket:refactory-worker:cog:660","inactive"]
            p.retire_listener()
            h.run.assert_called_once_with("sudo","-u","refactory-worker","unlink",p.CONTROL/"ipc/order.sock")

    def test_startup_confirmation(self):
        with TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)), patch.object(
                p.subprocess,"run") as call:
            call.return_value.returncode = 0
            with patch.object(p,"DEST",Path("/opt/refactory-training")):
                p.confirm_start(71)
            self.assertIn("/var/lib/refactory-training/RUN71/trials.csv",call.call_args.args[0])
            report = Path(tmp)/f"refactory-commissioning/{p.ORDER}-RUN71/report.txt"
            report.parent.mkdir(parents=True)
            report.write_text("declined")
            with self.assertRaisesRegex(SystemExit,"declined"):
                p.confirm_start(71)

    def test_stroke_handoff(self):
        from embodied_runtime.jobs import motor_stroke as b
        from scripts import finish_stroke as f
        keys = "ORDER NAME MODULE UNIT DEST CONTROL DESCRIPTION PINS".split()
        with patch.multiple(p, **{k:getattr(p,k) for k in keys}), patch.object(p,"host",create=True) as h, \
                patch.object(p,"idle"), patch.object(p,"start",return_value=(21,71,TASK)), \
                patch.object(p,"imports"), patch.object(p,"preflight"), patch.object(p,"arm") as arm, patch.object(p,"confirm_start"):
            p.select_stroke()
            self.assertEqual((p.NAME,p.CONTROL,p.PINS["sweep.py"]),(b.NAME,b.CONTROL,b.WORKER))
            self.assertEqual(p.sha256(Path(f.__file__).read_bytes()).hexdigest(),p.STROKE_FINISH)
            h.REV = "a"*40
            h.output.side_effect = [b.WORKER,p.STROKE_FINISH]
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/"plan"
                path.write_text(json.dumps(b.FULL))
                p.submit(str(path),None)
            raw, = arm.call_args.args
            self.assertEqual(json.loads(raw)["source"],71)
            call = h.run.call_args.args
            self.assertEqual(call[:2],("sudo","systemd-run"))
            self.assertIn("po0007-run71",call)
            self.assertIn(p.sha256(raw).hexdigest(),call)

    def test_stroke_supervisor(self):
        from scripts import finish_stroke as f
        with TemporaryDirectory() as tmp, patch.object(f,"GRANT",Path(tmp)/"grant"), \
                patch.object(f.pwd,"getpwuid",return_value=Mock(pw_name="operator")), \
                patch.object(f,"console") as console, patch.object(f,"child") as child, \
                patch.object(f.subprocess,"run") as stop:
            raw = json.dumps(dict(run=71,source=70,order="PO-0007",expires=p.time.time()+300)).encode()
            f.GRANT.write_bytes(raw)
            console.side_effect = [b"",b"run: RUN70\nstatus: completed\n",b"",b"run: RUN71\nstatus: completed\n"]
            with self.assertRaises(RuntimeError):
                f.main(p.sha256(raw).hexdigest(),"1000")
            stop.assert_not_called()
            f.main(p.sha256(raw).hexdigest(),"1000")
            self.assertFalse(f.GRANT.exists())
            self.assertEqual([a.args[0] for a in child.call_args_list],["operator","refactory-worker","operator"])
            self.assertEqual(child.call_args_list[1].args[1][-1],"70")


    def test_rocker_handoff(self):
        from embodied_runtime.jobs import motor_rocker as b
        from scripts import finish_rocker as f
        keys = "ORDER NAME MODULE UNIT DEST CONTROL DESCRIPTION PINS".split()
        with patch.multiple(p, **{k:getattr(p,k) for k in keys}), patch.object(p,"host",create=True) as h, \
                patch.object(p,"idle"), patch.object(p,"start",return_value=(21,71,TASK)), \
                patch.object(p,"imports"), patch.object(p,"preflight"), patch.object(p,"arm") as arm, patch.object(p,"confirm_start"):
            p.select_rocker()
            self.assertEqual((p.NAME,p.CONTROL,p.PINS["sweep.py"]),(b.NAME,b.CONTROL,b.WORKER))
            self.assertEqual(p.sha256(Path(f.__file__).read_bytes()).hexdigest(),p.ROCKER_FINISH)
            h.REV = "a"*40
            h.output.side_effect = [b.WORKER, p.PINS["observe.py"], p.PINS[p.UNIT], p.ROCKER_FINISH]
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/"plan"
                path.write_text(json.dumps(b.FULL))
                p.submit(str(path),None)
            raw, = arm.call_args.args
            self.assertEqual(json.loads(raw)["source"],71)
            call = h.run.call_args.args
            self.assertEqual(call[:2],("sudo","systemd-run"))
            self.assertIn("po0008-run71",call)
            self.assertIn(p.sha256(raw).hexdigest(),call)

    def test_rocker_supervisor(self):
        from scripts import finish_rocker as f
        with TemporaryDirectory() as tmp, patch.object(f,"GRANT",Path(tmp)/"grant"), \
                patch.object(f.pwd,"getpwuid",return_value=Mock(pw_name="operator")), \
                patch.object(f,"console") as console, patch.object(f,"child") as child, \
                patch.object(f.subprocess,"run") as stop:
            raw = json.dumps(dict(run=71,source=70,order="PO-0008",expires=p.time.time()+300)).encode()
            f.GRANT.write_bytes(raw)
            console.side_effect = [b"",b"run: RUN70\nstatus: completed\n",b"",b"run: RUN71\nstatus: completed\n"]
            with self.assertRaises(RuntimeError):
                f.main(p.sha256(raw).hexdigest(),"1000")
            stop.assert_not_called()
            f.main(p.sha256(raw).hexdigest(),"1000")
            self.assertFalse(f.GRANT.exists())
            self.assertEqual([a.args[0] for a in child.call_args_list],["operator","refactory-worker","operator"])
            self.assertEqual(child.call_args_list[1].args[1][-1],"70")
