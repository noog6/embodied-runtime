from hashlib import sha256
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch, Mock
from uuid import uuid4

from embodied_runtime.jobs import motor_envelope as e, motor_order as m


class EnvelopeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = dict(load_N_each=[0, 5, 6], pack_V=[7.4], cap_pct=[100],
                         guide_N=[.65], play_deg=[1.5])
        self.table = ",".join(e.FIELDS) + "\n" + "".join(
            f"{load},7.4,0.65,1.5,100,15,15,{error},{error},0,0,0.07,7,6.8,6,0,0,195,{ok}\n"
            for load, error, ok in [(0, .15, 1), (5, .467, 1), (6, .537, 0)])
        self.g = dict(order="PO-0003", job=16, run=64, source=64, task=str(uuid4()),
                      revision=e.REV, worker=e.WORKER, action="submit", plan=self.plan, expires=100)
        self.receipt = dict(owner=self.g.copy(), rows=3, status="complete", seconds=2,
                            sha256=sha256(self.table.encode()).hexdigest())
        job = NS(name=e.NAME, id=16, target="agent:cog", enabled=True, procedure_experiment=None)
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

    def test_bad_plan(self):
        for changes in (dict(load_N_each=[1]), dict(pack_V=[True]), dict(play_deg=[0,0]),
                        dict(cap_pct=[111]), dict(shell="pwd")):
            with self.assertRaises(ValueError):
                e.count(dict(self.plan, **changes))

    def test_prefix_and_rounded_miss(self):
        table = self.table.replace("0.537", "0.5")
        self.assertEqual(e.summarize(self.plan, table)["all_pass_through_N"], 5)
        self.assertEqual(e.summarize(self.plan, table)["passed"], 2)

    def test_corrupt_tables(self):
        for data in (self.table.replace("0.467", "nan"), self.table.replace("7.4", "8.4"),
                     self.table + "\n", self.table.splitlines()[0], self.table.replace("0.467", "1.9")):
            with self.assertRaises(ValueError):
                e.summarize(self.plan, data)

    def test_invalid_hash_and_owner(self):
        self.receipt["owner"].update(job=17)
        with self.assertRaises(ValueError):
            e.verified(self.packet(), self.g)
        self.receipt.update(owner=self.g, sha256="a" * 64)
        with self.assertRaises(ValueError):
            e.verified(self.packet(), self.g)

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
        backend.side_effect = ['{"submit":"PO-0003"}', "broken", '{"report":"Investigate."}']
        ok, _, report = await self.review()
        self.assertTrue(ok)
        self.assertEqual(json.loads(report.splitlines()[0])["passed"], 2)
        self.link.assert_awaited_once()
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
