"""Synthetic manual Job, real transport and accounting, simulated provider and engine."""
import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import socket
import struct
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime.jobs import inventory_admission as ledger, inventory_repair as r
from embodied_runtime.jobs import maintenance_repair as mr, maintenance_contract as wire
from embodied_runtime.jobs.maintenance import Order, Pins, canonical, digest, manifest
from embodied_runtime.jobs.model import JobTarget, JobRunStatus
from tests import test_inventory_delivery as fixtures
from tests.test_inventory_repair import backend, response
from tests.test_commission_evidence import fixture


def trust(root):
    original = Path.lstat
    def lstat(p):
        values = list(original(p))
        if p == root or p.parent == root and p.suffix == ".json" or (p.parent.parent == root and p.parent.name.startswith("maintenance-")) or (p.parent == root and p.name.startswith("maintenance-")):
            values[4] = 0
        return os.stat_result(values)
    return lstat


def worker(root, sock, task, failures):
    from factories.software import admission, maintenance_repair as peer, run
    admission.ROOT = root / "rf"
    admission.CONTROL = root

    class Peer:
        def getsockopt(self, *args):
            return struct.pack("3i", 1, os.geteuid()+1, 1)

        def __getattr__(self, name):
            return getattr(sock, name)

    def engine(folder, cmd, env, name):
        cid = folder.name * 64
        run.save(folder, "identity.json", dict(container=name, id=cid))
        data = fixture(cmd[-1], True)["evidence"]
        for index in failures:
            data["extension"][index][-1] = "fail"
        steps = [dict(operation=k, returncode=i, status="ok")
                 for i, k in enumerate(("rm", "exists"))]
        return dict(id=cid, status="infrastructure_error", outcome="infrastructure_error",
                    exit=0, cleanup=True, stdout=json.dumps(data), wall_s=1.0, cleanup_steps=steps)

    with sock, patch.object(Path, "lstat", trust(root)), patch.object(run, "execute", engine), \
            patch.object(peer.worker, "RUN47", digest(b"inert")), \
            patch.object(peer.worker, "pair", return_value=(root/f"maintenance-{task}"/"pair.json").read_bytes()):
        peer.handle(Peer(), peer.load(task), os.geteuid()+1)


@unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "paired checkout required")
class Chain(unittest.IsolatedAsyncioTestCase):
    boot = fixtures.Delivery.boot

    async def asyncSetUp(self):
        from factories.software import maintenance_repair as peer
        from factories.software.ancestor_checks import suite_digest
        from tempfile import TemporaryDirectory
        from tests.test_workspace_cognition import ScriptedBackend
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root/"rf").mkdir(mode=0o700)
        self.enterContext(patch.object(ledger, "CONTROL", self.root))
        self.enterContext(patch.object(mr, "STATE", self.root))
        self.backend = ScriptedBackend()
        await self.boot()
        for i in range(10):
            name = r.delivery.MAINTENANCE_JOB if i == 9 else f"job-{i}"
            self.app.jobs.create_job(name, target=JobTarget("agent", "cog"))
        for _ in range(48):
            run = self.app.jobs.create_run(8)
            self.app.jobs.transition_run(run.id, JobRunStatus.RUNNING)
            self.app.jobs.transition_run(run.id, JobRunStatus.COMPLETED)
        self.task = str(self.app.start_job_run(10).task.id)
        self.order = Order(str(uuid4()),10,49,self.task,int(time.time())+600,3,250000,suite_digest())
        self.state = self.root/self.order.assignment
        self.state.mkdir(mode=0o700)
        pins = Pins("a"*40,"b"*40,"c"*40,"d"*64,digest(b"inert"),digest(b"guide"))
        baseline = fixture(pins.source, False)
        for row in baseline["evidence"]["extension"]:
            row[2] = "fail"
        baseline["summary"]["failed"] = sorted(peer.INITIAL)
        pair = canonical(dict(contract="inventory-commission-v1", batch="demo",
                              bundle=peer.worker.bundle(), run47=baseline,
                              control=fixture(peer.worker.CONTROL, True)))
        with patch.object(peer.worker, "RUN47", pins.source), patch.object(peer.worker, "pair", return_value=pair):
            self.m = peer.preview(self.order, pins, "demo", digest(pair))
        self.marker = self.root/f"repair-{self.task}.json"
        self.marker.write_bytes(canonical(self.m))
        self.inputs = self.root/f"maintenance-{self.task}"
        self.inputs.mkdir()
        for key, data in [("inventory.py",b"inert"),("PRODUCT.md",b"guide"),("pair.json",pair),
                          ("manifest.json",manifest(self.order,pins,b"inert",b"guide",int(time.time())))]:
            (self.inputs/key).write_bytes(data)
        self.enterContext(patch.object(Path,"lstat",trust(self.root)))
        self.enterContext(patch.object(r.software,"authenticate"))
        model,self.calls = backend(response("one"),response("two"),response("three"))
        self.app._cognition_backend = model
    async def exercise(self, cases):
        children = []

        async def connect(path, **kwargs):
            self.assertEqual(path, str(self.root / "worker" / ("repair-" + self.task + ".sock")))
            client, server = socket.socketpair()
            proc = multiprocessing.get_context("spawn").Process(
                target=worker, args=(self.root, server, self.task, cases[len(children)]))
            proc.start()
            children.append(proc)
            server.close()
            return await asyncio.open_connection(sock=client, **kwargs)

        try:
            with patch.object(asyncio, "open_unix_connection", connect):
                await self.app.work_job_run_once(49)
        finally:
            for proc in children:
                proc.join(5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join()
        runs = [self.app.jobs.get_run(i+49) for i in range(len(cases))]
        self.assertTrue(all(row and row.status == JobRunStatus.COMPLETED for row in runs),
                        [row and row.result_report for row in runs])
        self.assertEqual([p.exitcode for p in children], [0]*len(cases))
        self.assertEqual(self.calls.await_count, len(cases))
        return runs

    async def test_chain(self):
        runs = await self.exercise([[0, 1], [1], []])
        self.assertIn("suite passed", runs[-1].result_report)
        self.assertEqual([run.job_id for run in runs], [10]*3)
        with ledger.transaction(self.state) as db:
            self.assertEqual(ledger._spent(db),1125)
            self.assertEqual(db.execute("SELECT SUM(reserved_s) FROM attempts").fetchone(),(90,))
        self.assertEqual(len(list((self.root/"rf").rglob("settled"))),3)
        self.assertEqual((self.inputs/"inventory.py").read_bytes(),b"inert")

    async def test_regression(self):
        runs = await self.exercise([[1],[0]])
        self.assertIn("regression",runs[-1].result_report)
        self.assertIsNone(self.app.jobs.get_run(51))

    async def test_missing_marker_never_falls_back(self):
        self.marker.unlink()
        await self.app.work_job_run_once(49)
        self.assertEqual(self.app.jobs.get_run(49).status, JobRunStatus.FAILED)
        self.calls.assert_not_awaited()

    async def test_changed_guide(self):
        (self.inputs/"PRODUCT.md").write_bytes(b"drift")
        await self.app.work_job_run_once(49)
        self.assertEqual(self.app.jobs.get_run(49).status, JobRunStatus.FAILED)
        self.calls.assert_not_awaited()

    async def test_insufficient_reservation(self):
        self.marker.write_bytes(canonical(dict(self.m, micro_usd=42191)))
        order = Order(**(vars(self.order) | dict(micro_usd=42191)))
        (self.inputs/"manifest.json").write_bytes(manifest(
            order, Pins(**self.m["pins"]), b"inert", b"guide", int(time.time())))
        await self.app.work_job_run_once(49)
        self.assertEqual(self.app.jobs.get_run(49).status, JobRunStatus.FAILED)
        self.calls.assert_not_awaited()

    async def test_stop_at_budget(self):
        self.marker.write_bytes(canonical(dict(self.m, micro_usd=42192)))
        order = Order(**(vars(self.order) | dict(micro_usd=42192)))
        (self.inputs/"manifest.json").write_bytes(manifest(
            order, Pins(**self.m["pins"]), b"inert", b"guide", int(time.time())))
        runs = await self.exercise([[0]])
        self.assertIn("insufficient remaining",runs[0].result_report)
        self.assertIsNone(self.app.jobs.get_run(50))


class Receipt(unittest.TestCase):
    def test_reject_unbound_or_contradictory(self):
        data = fixture("b"*64,False)
        grant = dict(source="b"*64,slot=1)
        data.update(grant=grant, submission="a"*64, verdict="fail")
        def review(packet):
            return mr.review(canonical(packet)+b"\n",grant,"a"*64,data["request"])
        self.assertEqual(review(data)["defects"][0]["priority"],"P1")
        for changes in (dict(grant=dict(grant,slot=2)), dict(cleanup=False), dict(verdict="pass"),
                        dict(request="f"*64), dict(submission="c"*64), dict(wall_s=32)):
            with self.assertRaises(ValueError):
                review(data | changes)
