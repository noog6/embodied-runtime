from hashlib import sha256
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch, Mock
from uuid import uuid4

from embodied_runtime.jobs import motor_balance as b, motor_envelope as e, motor_order as m


class BalanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = dict(cranks_deg=[[0, 0]], swing_deg=[0], stance=["Left"], pack_V=[7.4],
                         cut=[0, 1], step_us=[500])
        self.table = ",".join(b.FIELDS) + "\n" + (
            "0,0,0,Left,7.4,0,500,3.57279,3.59695,0.0,3.57279,3.59695,-0.01126,-0.0,-45.86712,0.06177,0.05779,0.00532,3.59695,0.0,0.00019,0.04658,7.31678,0,0,0.0466,0.0,0.0,1,0,1\n"
            "0,0,0,Left,7.4,1,500,3.57536,3.5944,0.0,3.57535,3.59442,-0.01125,-0.00013,-45.86726,0.79586,0.79586,0.00532,3.59695,0.0,0.00023,0.084,5.79305,1,0,0.084,0.4652,0.0,0,0,0\n"
        )
        self.g = dict(order="PO-0004", job=16, run=64, source=64, task=str(uuid4()),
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
        for change in (dict(cut=[False]), dict(cranks_deg=[[121, 0]]), dict(stance=["Left"]*2),
                       dict(pack_V=[5.9]), dict(step_us=[50]), dict(swing_deg=[26]), dict(shell="pwd")):
            with self.assertRaises(ValueError):
                b.count(dict(self.plan, **change))
        with self.assertRaises(ValueError):
            b.count(dict(self.plan, cranks_deg=[[x,0] for x in range(16)],
                         swing_deg=list(range(16)), step_us=[250,500]))

    def test_fault_separated(self):
        stats = b.summarize(self.plan, self.table)
        self.assertEqual(stats["normal"]["steady"], 1)
        self.assertEqual(stats["normal"]["transfer"], 0)
        self.assertEqual(stats["fault"]["cutoff"], 1)
        self.assertEqual(stats["fault"]["recovered"], 0)

    def test_corrupt_or_incomplete(self):
        for data in (self.table.replace("3.57279","nan"), self.table.replace("Left","Right"),
                     self.table + "\n", self.table.splitlines()[0],
                     self.table.replace(",1,0,1\n", ",1,1,1\n"),
                     self.table.replace(",0,0,0\n", ",0,0,1\n")):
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
        backend.side_effect = ['{"submit":"PO-0004"}', "broken", '{"report":"Investigate."}']
        ok, _, report = await self.review()
        self.assertTrue(ok)
        self.assertEqual(json.loads(report.splitlines()[0])["normal"]["steady"], 1)
        self.link.assert_awaited_once()
        self.assertEqual(self.link.await_args.kwargs["directory"], b.CONTROL)
        self.assertIn("PO-0004", backend.await_args.kwargs["instructions"])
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
