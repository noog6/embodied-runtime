"""No provider, real candidate program or container. Use RF_ADMISSION_PAIR for paired tests."""
import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from embodied_runtime.jobs import inventory_admission as ledger, inventory_repair as r, repair_call
from embodied_runtime.jobs.model import JobRunStatus
from tests import test_inventory_delivery as fixtures
from tests.test_inventory_admission import _trust_fixture


def response(source="draft"):
    return NS(model="gpt-6-luna", status="completed", service_tier="default",
              usage=NS(input_tokens=1000, output_tokens=500, total_tokens=1500),
              output_text=json.dumps(dict(source=source, reason="address failures")))


def backend(*replies):
    calls = AsyncMock(side_effect=replies)
    client = Mock(base_url="https://api.openai.com/v1")
    client.with_options.return_value = NS(max_retries=0, responses=NS(create=calls))
    return repair_call.OpenAIResponsesBackend(model="gpt-6-luna", client=client), calls


class Budget(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.m = dict(model="gpt-6-luna", max_input=272000, max_output=16384,
                      input_nano_usd=125, output_nano_usd=500, micro_usd=42192)

    async def call(self, model):
        return await repair_call.decide(model, self.state, self.m, str(uuid4()), {}, lambda: None)

    async def test_reserve_full_context(self):
        model, calls = backend(response())
        self.m["micro_usd"] -= 1
        with self.assertRaises(ValueError):
            await self.call(model)
        calls.assert_not_awaited()
        self.m["micro_usd"] += 1
        decision, cost = await self.call(model)
        self.assertEqual(cost, 375)
        self.assertEqual(decision["source"], "draft")
        self.assertEqual(calls.await_args.kwargs["tools"], [])
        self.assertEqual(calls.await_args.kwargs["max_output_tokens"], 16384)
        model._client.with_options.assert_called_with(max_retries=0, timeout=85)
        with self.assertRaises(ValueError):
            await self.call(model)
        calls.assert_awaited_once()

    async def test_unknown_usage(self):
        reply = response()
        reply.usage = None
        model, calls = backend(reply)
        with self.assertRaises(ValueError):
            await self.call(model)
        with self.assertRaises(ValueError):
            await self.call(model)
        calls.assert_awaited_once()

    async def test_failure_no_retry(self):
        model, calls = backend(TimeoutError())
        with self.assertRaises(TimeoutError):
            await self.call(model)
        with self.assertRaises(ValueError):
            await self.call(model)
        calls.assert_awaited_once()

    async def test_reject_unsupported(self):
        model, calls = backend()
        model._client.base_url = "https://example.org"
        with self.assertRaises(ValueError):
            await self.call(model)
        calls.assert_not_awaited()

    def test_strict_progress(self):
        step = NS(slot=1, failed={"same", "wal"}, mandate={**self.m, "attempts": 3})
        self.assertIsNone(r.stop_reason(step, {"wal"}, 0))
        for failed in ({"same", "wal"}, {"normal"}, {"same", "relative"}, set()):
            self.assertIsNotNone(r.stop_reason(step, failed, 0))
        self.assertIsNotNone(r.stop_reason(step, {"wal"}, 1))
        step.slot = 3
        self.assertIsNotNone(r.stop_reason(step, {"wal"}, 0))


def worker(root, sock, task, failures):
    from factories.software import acceptance, admission, repair, run
    from factories.software.export_checks import CASES
    admission.ROOT = root / "rf"
    admission.CONTROL = root
    run.SOURCE = run.digest(b"inert")
    repair.revision.SOURCE = run.SOURCE

    class Peer:
        def getsockopt(self, *args):
            return struct.pack("3i", 1, os.geteuid()+1, 1)

        def __getattr__(self, name):
            return getattr(sock, name)

    def engine(folder, cmd, env, name):
        run.save(folder, "identity.json", dict(container=name, id="a"*64))
        evidence = dict(suite="inventory-export-v2", self_test=0, lifecycle=True,
                        source=run.digest((folder / "inventory.py").read_bytes()),
                        failures={k: ["destination_changed"] for k in failures},
                        export_checks="fail" if failures else "pass",
                        cases={k: [0 if k == "normal" else 2, True, 0] for k in CASES})
        return dict(id="a"*64, status="infrastructure_error", outcome="infrastructure_error",
                    exit=0, cleanup=True, stdout=json.dumps(evidence), stderr="", wall_s=1.0,
                    cleanup_steps=[dict(operation=op, returncode=i, status="ok")
                                   for i, op in enumerate(("rm", "exists"))])

    with sock, patch.object(Path, "lstat", _trust_fixture(root)), patch.object(repair, "baseline"), \
            patch.object(acceptance, "preflight"), patch.object(run, "execute", engine):
        repair.handle(Peer(), repair.load(task), os.geteuid()+1)


@unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "requires paired ReFactory checkout")
class Chain(unittest.IsolatedAsyncioTestCase):
    boot = fixtures.Delivery.boot

    async def asyncSetUp(self):
        await fixtures.Delivery.asyncSetUp(self)
        self.path.unlink()
        (self.root / "rf").mkdir(mode=0o700)
        from factories.software import repair, run
        original = run.digest(b"inert")
        self.enterContext(patch.object(run, "SOURCE", original))
        self.enterContext(patch.object(r.software, "SOURCE", original))
        self.permission = repair.preview(46, self.task, int(time.time())+600)
        self.marker = self.root / ("repair-" + self.task + ".json")
        self.marker.write_bytes(r.canonical(self.permission))
        self.enterContext(patch.object(Path, "lstat", _trust_fixture(self.root)))
        self.enterContext(patch.object(r.software, "authenticate"))
        self.model, self.calls = backend(response("one"), response("two"), response("three"))
        self.app._cognition_backend = self.model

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
                await self.app.work_job_run_once(46)
        finally:
            for proc in children:
                proc.join(5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join()
        runs = [self.app.jobs.get_run(i+46) for i in range(len(cases))]
        self.assertTrue(all(row and row.status == JobRunStatus.COMPLETED for row in runs),
                        [row and row.result_report for row in runs])
        self.assertEqual([p.exitcode for p in children], [0]*len(cases))
        self.assertEqual(self.calls.await_count, len(cases))
        self.assertEqual(self.app.job_workspaces.read(8, "inventory.py").content, "inert")
        return runs

    async def test_successors(self):
        runs = await self.exercise([["same", "write_failure"], ["write_failure"], []])
        self.assertIn("suite passed", runs[-1].result_report)
        with ledger.transaction(self.state) as db:
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT task),SUM(reserved_s) FROM attempts").fetchone(),
                             (3, 90))
            self.assertEqual(ledger._spent(db), 1125)
        self.assertEqual(len(list((self.root/"rf").glob("*.claim"))), 3)

    async def test_regression(self):
        runs = await self.exercise([["write_failure"], ["same"]])
        self.assertIn("regression", runs[-1].result_report)
        self.assertIsNone(self.app.jobs.get_run(48))

    async def test_stop(self):
        reply = response()
        reply.output_text = json.dumps(dict(stop="Need product clarification"))
        self.calls.side_effect = [reply]
        runs = await self.exercise([[]])
        self.assertIn("Need product clarification", runs[0].result_report)
        self.assertIsNone(self.app.jobs.get_run(47))
        self.assertFalse(list((self.root/"rf").glob("*.claim")))

    async def test_insufficient_for_successor(self):
        self.permission["micro_usd"] = 42192
        self.marker.write_bytes(r.canonical(self.permission))
        runs = await self.exercise([["same"]])
        self.assertIn("insufficient remaining", runs[0].result_report)
        self.assertIsNone(self.app.jobs.get_run(47))

    async def test_revoked_before_reservation(self):
        def revoke(*args, **kwargs):
            self.marker.unlink()
            return NS(max_retries=0, responses=NS(create=self.calls))
        self.model._client.with_options.side_effect = revoke
        with patch.object(r.asyncio, "open_unix_connection") as connect:
            header = []
            writer = Mock(drain=AsyncMock())
            writer.write.side_effect = header.append
            reader = NS(readexactly=AsyncMock(side_effect=lambda n: r.digest(header[0][2:]).encode()))
            connect.return_value = reader, writer
            await self.app.work_job_run_once(46)
        self.calls.assert_not_awaited()
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.app.jobs.get_run(46).status, JobRunStatus.FAILED)
        self.assertIsNone(self.app.jobs.get_run(47))
