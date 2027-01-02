from hashlib import sha256
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch, Mock
from uuid import uuid4

from embodied_runtime.jobs import motor_dynamics as b, motor_envelope as e, motor_order as m


class DynamicsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = dict(strategy=["Penguin"], level=[1], period_ms=[760],
                         lead=["Left"], pack_V=[7.4], step_us=[500,250])
        self.table = ",".join(b.FIELDS) + "\n" + (
            "Penguin,1,760,Left,7.4,500,12.65546,-0.17306,0.7399,2.79684,0.12519,1.03946,0.02183,0.14583,0.05202,7.2683,0.0,3.5,4.0,0,0,0,1,1,554049ed9ccd3f121b29e55461023e205e57a131129163a1c75540245838597f\n"
            "Penguin,1,760,Left,7.4,250,12.71252,-0.17968,0.76803,2.79017,0.12515,1.05453,0.01031,0.14703,0.05199,7.26806,0.0,2.5,3.25,0,0,0,1,1,010469ed4f7553a59f2da626791dcd29907431b76732c887902df9f76d03b8e4\n"
        )
        self.g = dict(order="PO-0005", job=16, run=64, source=64, task=str(uuid4()),
                      revision=e.REV, worker=b.WORKER, action="submit", plan=self.plan, expires=100)
        self.receipt = dict(owner=self.g.copy(), rows=2, status="complete", seconds=2,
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

    def test_plan_limits(self):
        for change in (dict(level=[True]), dict(strategy=["../"]), dict(lead=["Left"]*2),
                       dict(pack_V=[5.9]), dict(step_us=[50]), dict(period_ms=[]), dict(shell="pwd")):
            with self.assertRaises(ValueError):
                b.count(dict(self.plan, **change))
        with self.assertRaises(ValueError):
            b.count({k:list(v) for k,v in zip(b.AXES,b.OPTIONS)})

    def test_step_pair(self):
        stats = b.summarize(self.plan, self.table)
        hits = stats["by_strategy"]["Penguin"]["paired_candidates"]
        self.assertEqual(hits[0]["forward_mm"], [12.65546, 12.71252])
        self.assertEqual(len(hits), 1)

    def test_corrupt_or_incomplete(self):
        for data in (self.table.replace("12.65546","nan"), self.table.replace("Left","Right"),
                     self.table + "\n", self.table.splitlines()[0],
                     self.table.replace(",0,0,0,1,1,", ",1,0,0,1,1,"),
                     self.table.replace("12.65546","-12.65546")):
            with self.assertRaises(ValueError):
                b.summarize(self.plan, data)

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
        backend.side_effect = ['{"submit":"PO-0005"}', "broken", '{"report":"Investigate."}']
        ok, _, report = await self.review()
        self.assertTrue(ok)
        self.assertEqual(json.loads(report.splitlines()[0])["by_strategy"]["Penguin"]["paired"], 1)
        self.link.assert_awaited_once()
        self.assertEqual(self.link.await_args.kwargs["directory"], b.CONTROL)
        self.assertIn("PO-0005", backend.await_args.kwargs["instructions"])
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
