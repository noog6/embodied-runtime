"""Synthetic cross-repository repair. Real framing, ledger and Job succession."""
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime.jobs import availability_contract as contract, availability_repair as adapter
from embodied_runtime.jobs import inventory_admission as ledger, inventory_repair as r
from embodied_runtime.jobs import maintenance_repair as mr
from embodied_runtime.jobs.maintenance import Order, canonical, digest
from embodied_runtime.jobs.model import JobTarget, JobRunStatus
from tests import test_maintenance_repair as old
from tests.test_inventory_repair import backend, response


class Contract(unittest.TestCase):
    def test_bounds(self):
        order = Order(str(uuid4()), 13, 55, str(uuid4()), int(time.time())+300, 3, 250000,
                      contract.BUNDLE)
        for change in (dict(run=53), dict(job=12), dict(attempts=4), dict(micro_usd=250001),
                       dict(expires=1), dict(suite_sha256="0"*64)):
            with self.assertRaises(ValueError):
                contract.mandate(Order(**(vars(order) | change)), "a"*64, "b"*64)

    def test_feedback(self):
        text = adapter.initial()
        self.assertEqual(text.count("S3/P2"), 2)
        self.assertIn("invalid_store", text)
        self.assertIn("4 times", text)
        for forbidden in ("assert", "DatabaseError", "OperationalError", "except", "pragma"):
            self.assertNotIn(forbidden, text + adapter.INSTRUCTIONS + adapter.GOAL)


def serve(root, sock, task, case):
    from factories.software import admission, maintenance_repair as peer, run
    from operations import repair, worker
    from operations.tests.test_worker import observations
    admission.ROOT = root / "rf"
    admission.CONTROL = root
    inputs = root / ("maintenance-" + task)

    class Peer:
        def getsockopt(self, *args):
            return struct.pack("3i", 1, os.geteuid()+1, 1)

        def __getattr__(self, key):
            return getattr(sock, key)

    def engine(folder, cmd, env, name):
        cid = folder.name * 64
        run.save(folder, "identity.json", dict(container=name, id=cid))
        rows = observations()
        if case in ("optimized", "both"):
            rows["optimized"] = dict(value=0)
        if case == "both":
            rows["locked"] = dict(value=dict(status="invalid_store"))
        if case == "regression":
            rows["mixed"] = rows["empty"]
        steps = [dict(operation=k, returncode=i, status="ok")
                 for i, k in enumerate(("rm", "exists"))]
        return dict(id=cid, status="infrastructure_error", outcome="infrastructure_error",
                    exit=0, cleanup=True, stdout=json.dumps(rows), wall_s=1.0, cleanup_steps=steps)

    with sock, patch.object(Path, "lstat", old.trust(root)), patch.object(run, "execute", engine), \
            patch.object(repair, "inventory", return_value=b"frozen"), \
            patch.multiple(peer.available, MODULE=digest(b"draft"),
                           CONTROL=digest((inputs/"control.json").read_bytes()),
                           RESULT=digest((inputs/"baseline.json").read_bytes())), \
            patch.object(worker, "read_result", return_value=json.loads((inputs/"baseline.json").read_bytes())):
        peer.handle(Peer(), peer.load(task), os.geteuid()+1)


@unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "paired checkout required")
class Chain(unittest.IsolatedAsyncioTestCase):
    boot = old.Chain.boot

    async def asyncSetUp(self):
        from operations import repair
        from operations.tests.test_worker import observations
        from factories.software import maintenance_repair as peer
        from tests.test_workspace_cognition import ScriptedBackend
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(ledger, "CONTROL", self.root))
        self.enterContext(patch.object(mr, "STATE", self.root))
        self.backend = ScriptedBackend()
        await self.boot()
        for i in range(13):
            name = r.delivery.MAINTENANCE_JOB if i == 12 else f"job-{i}"
            self.app.jobs.create_job(name, target=JobTarget("agent", "cog"))
        for _ in range(54):
            run = self.app.jobs.create_run(8)
            self.app.jobs.transition_run(run.id, JobRunStatus.RUNNING)
            self.app.jobs.transition_run(run.id, JobRunStatus.COMPLETED)
        self.task = str(self.app.start_job_run(13).task.id)
        order = Order(str(uuid4()), 13, 55, self.task, int(time.time())+600, 3, 250000, contract.BUNDLE)
        self.state = self.root/order.assignment
        self.state.mkdir(mode=0o700)
        self.inputs = self.root/f"maintenance-{self.task}"
        self.inputs.mkdir()
        control = canonical(dict(evidence=observations()))
        baseline = canonical(dict(summary=dict(original=dict(verdict="pass"), mutations=[],
                                                inconclusive=[], additional_failures=["locked", "optimized"])))
        for key, data in (("control", control), ("baseline", baseline)):
            (self.inputs/f"{key}.json").write_bytes(data)
            path = self.root/"rf"/"operations"/"run53"/("available002-control" if key == "control" else "available002")
            path.mkdir(parents=True)
            (path/"result.json").write_bytes(data)
        (self.root/"rf").chmod(0o700)
        (self.inputs/"availability.py").write_bytes(b"draft")
        self.enterContext(patch.multiple(contract, MODULE=digest(b"draft"),
                                         CONTROL=digest(control), RESULT=digest(baseline)))
        self.m = contract.mandate(order, r.software.IMAGE, repair.controller(peer.controller()))
        self.marker = self.root/f"repair-{self.task}.json"
        self.marker.write_bytes(canonical(self.m))
        self.enterContext(patch.object(Path, "lstat", old.trust(self.root)))
        self.enterContext(patch.object(r.software, "authenticate"))
        self.enterContext(patch.object(old, "worker", serve))
        model, self.calls = backend(response("one"), response("two"))
        self.app._cognition_backend = model

    async def test_reduction(self):
        runs = await old.Chain.exercise(self, ["optimized", "pass"], start=55)
        self.assertIn("suite passed", runs[-1].result_report)
        self.assertIsNone(self.app.jobs.get_run(57))
        for i, call in enumerate(self.calls.await_args_list):
            prompt = json.loads(call.kwargs["input"])
            self.assertEqual(prompt["source"], ("draft", "one")[i])
            self.assertEqual(prompt["failed"], (["locked", "optimized"], ["optimized"])[i])
            self.assertNotIn("guide", prompt)
            self.assertNotIn("wrong-schema", call.kwargs["input"])
            self.assertEqual(call.kwargs["tools"], [])
            self.assertIn("availability.py", call.kwargs["instructions"])
        with ledger.transaction(self.state) as db:
            self.assertEqual(ledger._spent(db), 750)
            for slot, raw in db.execute("SELECT slot,receipt FROM attempts"):
                settled = self.root/"rf"/"maintenance-repairs"/self.m["assignment"]/str(slot)/"settled"
                self.assertEqual(settled.read_bytes()+b"\n", raw)
                self.assertEqual(json.loads(raw)["grant"]["path"], "availability.py")

    async def test_regression(self):
        runs = await old.Chain.exercise(self, ["regression"], start=55)
        self.assertIn("regression", runs[0].result_report)
        self.assertIsNone(self.app.jobs.get_run(56))

    async def test_no_progress(self):
        await old.Chain.exercise(self, ["both"], start=55)
        self.assertIsNone(self.app.jobs.get_run(56))

    async def test_budget(self):
        self.marker.write_bytes(canonical(dict(self.m, micro_usd=42192)))
        await old.Chain.exercise(self, ["optimized"], start=55)
        self.assertIsNone(self.app.jobs.get_run(56))

    async def test_reject_contradictions(self):
        from operations.tests.test_worker import observations
        rows = observations()
        control = {"evidence": rows}
        grant = dict(path="availability.py", source="a"*64)
        packet = dict(grant=grant, request="b"*64, submission="c"*64, id="d"*64,
                      cleanup=True, wall_s=1, evidence=rows,
                      summary=adapter.score(rows, control["evidence"]), verdict="pass")

        def verify(data):
            return adapter.review(canonical(data)+b"\n", grant, "c"*64, "b"*64, self.inputs)

        self.assertEqual(verify(packet)["defects"], [])
        for change in (dict(cleanup=False), dict(verdict="fail"), dict(wall_s=31),
                       dict(request="e"*64), dict(grant={}), dict(submission="f"*64),
                       dict(evidence=rows | {"optimized": {"value": 0}}),
                       dict(evidence=rows | {"locked": {"gap": "precondition"}})):
            with self.assertRaises(ValueError):
                verify(packet | change)

    async def test_changed_control(self):
        (self.inputs/"control.json").write_bytes(b"changed")
        await self.app.work_job_run_once(55)
        self.assertEqual(self.app.jobs.get_run(55).status, JobRunStatus.FAILED)
        self.calls.assert_not_awaited()
