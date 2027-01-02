from hashlib import sha256
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch, Mock
from uuid import uuid4

from embodied_runtime.jobs import motor_rocker as b, motor_envelope as e, motor_order as m


class RockerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = b.PILOT
        self.table = self.fixture(self.plan)
        self.g = dict(order="PO-0008", job=16, run=64, source=64, task=str(uuid4()),
                      revision=e.REV, worker=b.WORKER, action="submit", plan=self.plan, expires=100)
        self.receipt = dict(owner=self.g.copy(), rows=240, manifest="a"*64, status="complete", seconds=2,
                            sha256=sha256(self.table.encode()).hexdigest())
        job = NS(name=b.NAME, id=16, target="agent:cog", enabled=True, procedure_experiment=None)
        self.current = NS(job=job, run=NS(id=64), task=NS(id=self.g["task"]))
        self.ctx = NS(cost_origin="manual", simulation_authorized=False, assignment=None,
                      repair_step=None, binding=self.current)
        self.app = NS(profile=NS(identifier="cog"), jobs=NS(get_job=Mock(return_value=job)),
                      _job_work_binding_matches=Mock(return_value=True),
                      _cognition_backend=NS(respond=AsyncMock()))
        self.enterContext(patch.object(m.sys, "platform", "linux"))
        self.enterContext(patch.object(e, "load", return_value=self.g))
        self.link = self.enterContext(patch.object(m, "exchange"))

    def packet(self):
        return e.canonical(dict(csv=self.table, receipt=self.receipt,
                                token=sha256(e.canonical(self.g)).hexdigest())) + b"\n"

    async def review(self, origin="manual"):
        return await m.review(self.app, self.ctx, origin, (self.current, None, None))

    def fixture(self, plan):
        import csv, io, itertools
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(b.HEADER)
        grid = itertools.product(plan["checkpoints"], b.KINDS, range(plan["scenarios"]), (0,1), (500,250))
        for n,(gen,kind,idx,side,step) in enumerate(grid,1):
            writer.writerow([n+gen*20*plan["population"],kind,gen,"holdout",idx,side,step,
                             b.horizon(plan,gen),e.canonical(b.TESTS[idx]).decode(),
                             json.dumps(b.SEEDS.get(kind,[0]*b.dimensions(kind))),30,12.65546,0,0,3,.05,.1,7,1,2,.33,4,5,6,4,3,.2,10,10,1,round(12.65546/(b.horizon(plan,gen)*.8+1.35),6),10,11,800,0,0,0,1,1])
        return stream.getvalue()

    def test_full(self):
        stats = b.summarize(b.FULL,self.fixture(b.FULL))
        self.assertEqual((stats["cases"],stats["training"],stats["holdout"]),(50000,49200,800))
        self.assertEqual(b.highlights(stats)["paired_passes_by_checkpoint"]["Drive"],[8]*5)
        for change in (dict(seed=True),dict(population=25),dict(shell="pwd")):
            with self.assertRaises(ValueError):
                b.count(dict(b.FULL,**change))

    def test_corrupt(self):
        for data in (self.table.replace("12.65546","nan"),self.table.replace(",11,800,",",181,800,"),self.table.replace(",11,800,",",11,810,"),self.table.replace(",4,3,0.2,",",1,3,0.2,"),self.table.replace("Gorilla","Rocker"),
                     self.table.replace(",500,",",250,"),self.table.splitlines()[0],
                     self.table.replace(",0,0,0,1,1",",1,0,0,1,1"),self.table.replace("12.65546","-4")):
            with self.assertRaises(ValueError):
                b.summarize(self.plan,data)
        self.receipt.update(manifest="bad")
        with self.assertRaises(ValueError):
            e.verified(self.packet(),self.g,b)

    def test_wrong_contract(self):
        with self.assertRaises(ValueError):
            e.verified(self.packet(), self.g)

    def test_invalid_hash_and_owner(self):
        self.receipt["owner"].update(job=17)
        with self.assertRaises(ValueError):
            e.verified(self.packet(), self.g, b)
        self.receipt.update(owner=self.g, sha256="a" * 64)
        with self.assertRaises(ValueError):
            e.verified(self.packet(), self.g, b)

    async def test_decline_and_heartbeat(self):
        self.assertTrue(m.selected("cog", self.ctx))
        self.assertFalse(m.selected("mira", self.ctx))
        with self.assertRaises(ValueError):
            await self.review("heartbeat")
        self.app._cognition_backend.respond.return_value = '{"decline":"hold"}'
        self.assertFalse((await self.review())[0])
        self.link.assert_not_called()

    async def test_submit_and_recover_report_once(self):
        self.link.return_value = self.packet()
        backend = self.app._cognition_backend.respond
        backend.side_effect = ['{"submit":"PO-0008"}', "broken", '{"report":"Investigate."}']
        ok, _, report = await self.review()
        self.assertTrue(ok)
        self.assertEqual(json.loads(report.splitlines()[0])["paired_passes_by_checkpoint"]["Pulse"], [2]*2)
        self.assertEqual(self.link.await_args.kwargs["timeout"],43250)
        self.link.assert_awaited_once()
        self.assertEqual(self.link.await_args.kwargs["directory"], b.CONTROL)
        self.assertIn("PO-0008", backend.await_args.kwargs["instructions"])
        self.assertTrue(all(c.kwargs["tools"] == () for c in backend.await_args_list))

    async def test_inspect_never_submits(self):
        self.g.update(action="inspect", run=65, task=str(uuid4()))
        self.link.return_value = self.packet()
        backend = self.app._cognition_backend.respond
        backend.return_value = '{"report":"Historical."}'
        ok, _, report = await self.review()
        self.assertTrue(ok)
        self.assertTrue(json.loads(report.splitlines()[0])["historical"])
        backend.assert_awaited_once()

    async def test_authorized_budget_at_decision(self):
        backend = self.app._cognition_backend.respond
        backend.return_value = '{"decline":"hold"}'
        for plan, expected in [(b.FULL,"49200 + 800 = 50000"),(b.PILOT,"160 + 80 = 240")]:
            self.g.update(plan=plan)
            self.assertFalse((await self.review())[0])
            prompt = backend.await_args.args[0]
            self.assertIn(expected,prompt)
            self.assertIn("Fixed scenarios apply only to evaluation",prompt)
            self.assertIn("2 leads × 2 timesteps",prompt)
        self.link.assert_not_awaited()
