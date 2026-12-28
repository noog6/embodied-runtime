"""Offline inventory order. No model calls and no live worker."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

from embodied_runtime.jobs import inventory_admission as a


def grant(i):
    return dict(owner=dict(run=45+i, task=str(UUID(int=i))), slot=i, bundle="a"*64,
                source=sha256(str(i).encode()).hexdigest())


class Budget(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_restart_and_limits(self):
        for i in range(1, 4):
            g, frame = grant(i), str(i).encode()
            digest = sha256(frame).hexdigest()
            a.reserve(self.root, g, frame)
            with self.assertRaises(ValueError):
                a.reserve(self.root, grant(i+1), b"x")
            a.acknowledge(self.root, g, digest, b"ack")
            a.settle(self.root, g, digest, b"ack", b"fixture", "fail")
            with self.assertRaises(ValueError):
                a.settle(self.root, g, digest, b"ack", b"fixture", "pass")
        with self.assertRaises(ValueError):
            a.reserve(self.root, grant(4), b"4")
        with a.transaction(self.root) as db:
            self.assertEqual(db.execute("SELECT SUM(reserved_s) FROM attempts").fetchone(), (90,))

    def test_race_and_success(self):
        def attempt(_):
            try:
                a.reserve(self.root, grant(1), b"1")
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, range(2))), 1)
        digest = grant(1)["source"]
        a.acknowledge(self.root, grant(1), digest, b"ack")
        a.settle(self.root, grant(1), digest, b"ack", b"fixture", "pass")
        with self.assertRaises(ValueError):
            a.reserve(self.root, grant(2), b"2")

    def test_precharge(self):
        one, two, three = (str(UUID(int=i)) for i in range(1, 4))
        for maximum in (0, True, None, 1.0, -1, 250001):
            with self.assertRaises(ValueError):
                a.reserve_call(self.root, one, maximum)
        a.reserve_call(self.root, one, 200000)
        for actual in (None, 200001, True):
            with self.assertRaises(ValueError):
                a.record_call(self.root, one, actual)
        with self.assertRaises(ValueError):
            a.reserve_call(self.root, two, 1)
        with self.assertRaises(ValueError):
            a.reserve(self.root, grant(1), b"1")
        a.record_call(self.root, one, 150000)
        with self.assertRaises(sqlite3.IntegrityError):
            a.reserve_call(self.root, one, 1)
        a.reserve_call(self.root, two, 100000)
        a.record_call(self.root, two, 100000)
        with self.assertRaises(ValueError):
            a.reserve_call(self.root, three, 1)


class Submission(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        g = grant(1)
        self.text = "1"
        job = NS(id=8, enabled=True, target="agent:cog", procedure_experiment=False)
        current = NS(job=job, run=NS(job_id=8, id=46), task=NS(id=g["owner"]["task"]))
        binding = (current, object(), object())
        self.context = NS(binding=current, simulation_authorized=False, cost_origin="manual",
                          assignment=False)
        ws = NS(read=lambda *args, **kwargs: NS(
            path="inventory.py", content_version=g["source"], size_bytes=1, offset_chars=0,
            content=self.text, next_offset_chars=1, total_chars=1, truncated=False))
        app = NS(profile=NS(identifier="cog"), jobs=NS(get_job=lambda i: job),
                 job_workspaces=ws, _current_job_workspace_authority=Mock(return_value=binding))
        self.args = (app, self.context, "manual", binding, self.root)
        self.enterContext(patch.object(a, "CONTROL", self.root))
        self.enterContext(patch.object(a, "load", return_value=g))
        self.authenticate = self.enterContext(patch.object(a.software, "authenticate"))
        self.writer = Mock(drain=AsyncMock())
        self.reader = asyncio.StreamReader()
        self.connect = self.enterContext(patch.object(
            asyncio, "open_unix_connection", AsyncMock(return_value=(self.reader, self.writer))))

    async def test_peer(self):
        self.authenticate.side_effect = ValueError
        with self.assertRaises(ValueError):
            await a.submit(*self.args)
        self.writer.write.assert_not_called()

    async def test_wrong_context(self):
        self.context.cost_origin = "scheduled"
        with self.assertRaises(ValueError):
            await a.submit(*self.args)
        self.connect.assert_not_called()

    async def test_changed_before_commit(self):
        def staged(raw):
            self.text = "2"
            self.reader.feed_data(raw[:64] + sha256(raw[68:]).hexdigest().encode() + bytes(32))
        self.writer.write.side_effect = staged
        with self.assertRaises(ValueError):
            await a.submit(*self.args)
        self.writer.write.assert_called_once()
        self.writer.close.assert_called_once()

    async def test_false_ack_no_retry(self):
        self.reader.feed_data(bytes(160))
        with self.assertRaises(ValueError):
            await a.submit(*self.args)
        with self.assertRaises(ValueError):
            await a.submit(*self.args)
        self.writer.write.assert_called_once()


def _worker(root, sock, task, index):
    """Opt-in companion test. Run the actual controller with a synthetic engine."""
    import json
    import struct
    from factories.software import acceptance, admission, run
    from factories.software.export_checks import CASES

    admission.ROOT = root / "rf"
    admission.CONTROL = root

    def engine(folder, cmd, env, name):
        if not (folder / "authorized.json").is_file():
            raise AssertionError("missing pre-start request binding")
        run.save(folder, "identity.json", dict(container=name, id="a"*64))
        failures = {"write_failure": ["destination_changed"]} if index == 1 else {}
        evidence = dict(suite="inventory-export-v2", self_test=0, lifecycle=index != 2,
                        source=run.digest((folder / "inventory.py").read_bytes()),
                        failures=failures, export_checks="fail" if failures else "pass",
                        cases={key: [0 if key == "normal" else 2, True, 0] for key in CASES})
        return dict(id="a"*64, status="infrastructure_error", outcome="infrastructure_error",
                    exit=0, cleanup=True, stdout=json.dumps(evidence), stderr="private", wall_s=1.0,
                    cleanup_steps=[dict(operation=op, returncode=i, status="ok")
                                   for i, op in enumerate(("rm", "exists"))])

    class Peer:
        def getsockopt(self, *args):
            return struct.pack("3i", 1, os.geteuid()+1, 1)

        def __getattr__(self, name):
            return getattr(sock, name)

    with sock, patch.object(Path, "lstat", _trust_fixture(root)), \
            patch.object(acceptance, "preflight"), patch.object(run, "execute", engine):
        admission.handle(Peer(), task, os.geteuid()+1)


def _trust_fixture(root):
    original = Path.lstat

    def stat(path):
        values = list(original(path))
        if path == root or (path.parent == root and path.suffix == ".json"):
            values[4] = 0
        return os.stat_result(values)
    return stat


@unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1",
                     "requires paired ReFactory checkout on unprivileged Linux")
class Paired(unittest.IsolatedAsyncioTestCase):
    async def test_three_revisions(self):
        import multiprocessing
        import socket
        import time
        from factories.software import admission

        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        for child in ("rf", "rt"):
            (root / child).mkdir(mode=0o700)
        self.enterContext(patch.object(a, "CONTROL", root))
        self.enterContext(patch.object(a.software, "authenticate"))
        for i in range(1, 4):
            task = str(UUID(int=i))
            source = grant(i)["source"]
            g = admission.preview(45+i, task, source, i, int(time.time())+600)
            (root / ("revision-" + task + ".json")).write_bytes(admission.canonical(g))
            job = NS(id=8, enabled=True, target="agent:cog", procedure_experiment=False)
            owner = NS(task=NS(id=task), job=job, run=NS(id=45+i, job_id=8))
            binding = (owner, object(), object())
            ctx = NS(binding=owner, cost_origin="manual", assignment=False, simulation_authorized=False)
            page = NS(path="inventory.py", content_version=source, size_bytes=1, content=str(i),
                      offset_chars=0, next_offset_chars=1, total_chars=1, truncated=False)
            app = NS(profile=NS(identifier="cog"), job_workspaces=NS(read=Mock(return_value=page)),
                     jobs=NS(get_job=Mock(return_value=job)),
                     _current_job_workspace_authority=Mock(return_value=binding))
            client, server = socket.socketpair()
            proc = multiprocessing.get_context("spawn").Process(
                target=_worker, args=(root, server, task, i))
            proc.start()
            server.close()

            async def connect(path, **kwargs):
                self.assertEqual(path, str(root / "worker" / ("revision-" + task + ".sock")))
                return await asyncio.open_connection(sock=client, **kwargs)

            try:
                with patch.object(Path, "lstat", _trust_fixture(root)), \
                        patch.object(asyncio, "open_unix_connection", connect):
                    view = await a.submit(app, ctx, "manual", binding, root / "rt")
            finally:
                proc.join(5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join()
            self.assertEqual(proc.exitcode, 0)
            self.assertEqual(view["receipt"]["verdict"], "pass" if i == 3 else "fail")
            self.assertEqual([d["case"] for d in view["defects"]],
                             [["write_failure"], ["lifecycle"], []][i-1])
