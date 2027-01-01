import json
from hashlib import sha256
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from embodied_runtime.jobs import motor_order as m


class MotorOrderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.job = NS(id=20, name=m.NAME, target="agent:cog", enabled=True, procedure_experiment=None)
        current = NS(job=self.job, run=NS(id=60), task=NS(id=uuid4()))
        self.binding = (current, None, None)
        self.ctx = NS(binding=current, cost_origin="manual", simulation_authorized=False,
                      assignment=None, repair_step=None)
        self.app = NS(profile=NS(identifier="cog"), jobs=NS(get_job=Mock(return_value=self.job)),
                      _job_work_binding_matches=Mock(return_value=True),
                      _cognition_backend=NS(respond=AsyncMock(return_value='{"submit":"PO-0002"}')))
        self.grant = dict(order="PO-0002", revision=m.REV, job=20, run=60,
                          task=str(current.task.id), expires=123, broker=m.BROKER, action="submit")
        self.enterContext(patch.object(m, "load", return_value=self.grant))
        self.link = self.enterContext(patch.object(m, "exchange"))
        self.enterContext(patch.object(m.sys, "platform", "linux"))

    def packet(self, result):
        return m.canonical(dict(token=sha256(m.canonical(self.grant)).hexdigest(),
                                result=result)) + b"\n"

    async def test_manual_only(self):
        with self.assertRaises(ValueError):
            await m.review(self.app, self.ctx, "heartbeat", self.binding)
        self.link.assert_not_called()

    async def test_decline(self):
        self.app._cognition_backend.respond.return_value = '{"decline":"hold"}'
        self.assertFalse((await m.review(self.app, self.ctx, "manual", self.binding))[0])
        self.link.assert_not_called()

    async def test_lost_binding(self):
        self.app._job_work_binding_matches.side_effect = [True, False]
        with self.assertRaises(ValueError):
            await m.review(self.app, self.ctx, "manual", self.binding)
        self.link.assert_not_called()

    async def test_incomplete_and_wrong_owner(self):
        result = dict(assessment="incomplete", owner=self.grant, error="TimeoutError")
        self.link.return_value = self.packet(result)
        ok, _, report = await m.review(self.app, self.ctx, "manual", self.binding)
        self.assertFalse(ok)
        self.assertIn("TimeoutError", report)
        result["owner"] = dict(self.grant, run=61)
        with self.assertRaises(ValueError):
            m.verified(self.packet(result), self.grant)

    async def test_report_and_tamper(self):
        evidence = {key: "fixture" for key in ("loads.csv", "motion.csv", "sensitivity.csv")}
        hashes = dict(m.HASHES, **{key: sha256(b"fixture").hexdigest() for key in evidence})
        receipt = dict(order="PO-0002", revision=m.REV, seconds=1, status="review",
                       different=["inertias.csv"],
                       packages={"mujoco": "4.2.0", "numpy": "2.3.5", "trimesh": "5.2.6"})
        result = dict(owner=self.grant.copy(), assessment="rounding_only", receipt=receipt,
                      hashes=dict(hashes, **{"inertias.csv": "0" * 64}), evidence=evidence)
        with patch.dict(m.HASHES, hashes):
            self.link.return_value = self.packet(result)
            self.app._cognition_backend.respond.side_effect = [
                '{"submit":"PO-0002"}', '{"report":"Inspect play."}', '{"report":"Historical."}']
            ok, _, report = await m.review(self.app, self.ctx, "manual", self.binding)
            self.assertTrue(ok)
            self.assertEqual(json.loads(report.splitlines()[0])["status"], "review")
            self.grant.update(action="inspect", run=61, task=str(uuid4()))
            self.link.return_value = self.packet(result)
            ok, _, report = await m.review(self.app, self.ctx, "manual", self.binding)
            self.assertTrue(ok)
            self.assertTrue(json.loads(report.splitlines()[0])["historical"])
            evidence["motion.csv"] = "tampered"
            with self.assertRaises(ValueError):
                m.verified(self.packet(result), self.grant)
