import asyncio
import json
import os
import socket
import sys
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime import inventory_query as q
from embodied_runtime.app import RobotApplication, ApplicationOptions
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.interaction import CONSOLE_DIALOGUE, VOICE_DIALOGUE
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


def permit():
    now = int(time.time())
    return dict(request_id=str(uuid4()), snapshot_sha256="a"*64, snapshot_at=now, expires=now+300)


def response(p):
    return dict(contract=q.CONTRACT, scope="all", dataset="lab-synthetic",
                physical_verification="unknown", source_sha256=q.SOURCE, adapter_sha256=q.ADAPTER,
                snapshot_at=p["snapshot_at"], snapshot_sha256=p["snapshot_sha256"],
                request_id=p["request_id"], observed_at=p["snapshot_at"], status="ok",
                coverage="complete", units=12, distinct_ids=3)


class Query(unittest.IsolatedAsyncioTestCase):
    def test_review(self):
        p = permit()
        now = p["snapshot_at"]
        def read(obj, delay=0):
            return q.review(json.dumps(obj).encode(), p, now, now+delay)
        good = response(p)
        self.assertEqual(read(good)["units"], 12)
        self.assertEqual(read(dict(good, units=0, distinct_ids=0))["units"], 0)
        for change in (dict(units=True), dict(distinct_ids=13), dict(units=2**53),
                       dict(scope="boards"), dict(dataset="production"), dict(observed_at=now+1),
                       dict(snapshot_sha256="b"*64), dict(adapter_sha256="c"*64),
                       dict(source_sha256="d"*64), dict(request_id=str(uuid4())),
                       dict(rows=[]), dict(status="partial"), dict(physical_verification="yes")):
            with self.assertRaises(ValueError):
                read(good | change)
        with self.assertRaises(ValueError):
            read(good, 5)
        for status in q.ERRORS:
            error = dict(good, status=status, coverage="unknown")
            del error["units"], error["distinct_ids"]
            self.assertNotIn("units", read(error))

    def test_scope(self):
        with patch.object(q, "permit", side_effect=AssertionError):
            for args in (("mira", CONSOLE_DIALOGUE), ("cog", VOICE_DIALOGUE), ("cog", None)):
                self.assertIsNone(q.offer(*args))

    @unittest.skipUnless(sys.platform == "linux", "Linux peer credentials")
    async def test_roundtrip(self):
        loop = asyncio.get_running_loop()
        p = permit()
        self.enterContext(patch.object(q, "permit", return_value=p))
        self.enterContext(patch.object(q, "offer", return_value=p))
        self.enterContext(patch.object(q, "identities", return_value=os.getuid()))
        async def ask(args):
            client, peer = socket.socketpair()
            with client, peer, patch.object(socket, "socket", return_value=client), \
                    patch.object(loop, "sock_connect"):
                peer.sendall(json.dumps(response(p)).encode())
                peer.shutdown(socket.SHUT_WR)
                result = await q.query("cog", CONSOLE_DIALOGUE, p, args)
                if "units" in result:
                    self.assertEqual(json.loads(peer.recv(257)),
                                     dict(request_id=p["request_id"], scope="all", contract=q.CONTRACT))
                return result
        self.assertEqual((await ask("{}"))["units"], 12)
        self.assertNotIn("units", await ask('{"path":"elsewhere"}'))
        with patch.object(q, "current", side_effect=[True, False]):
            self.assertNotIn("units", await ask("{}"))
        with patch.object(loop, "sock_recv", side_effect=TimeoutError):
            self.assertEqual((await ask("{}"))["status"], "timeout")
        with patch.object(loop, "sock_recv", side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                await ask("{}")
        with patch.object(q, "identities", return_value=os.getuid()+1):
            self.assertNotIn("units", await ask("{}"))

    async def test_dialogue(self):
        backend = ScriptedBackend([(q.TOOL.name, {})], final="Synthetic inventory only.")
        app = RobotApplication(RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
                               ApplicationOptions(initiative_enabled=False),
                               platform_provider=Platform(), cognition_backend=backend)
        await app.start()
        self.assertNotIn(q.TOOL, app.cognition_tools())
        self.assertNotIn(q.TOOL, app.acquisition_tools())
        p = permit()
        with patch.object(q, "offer", return_value=p), patch.object(q, "current", return_value=True), \
                patch.object(q, "query", return_value={"status":"partial"}) as query:
            await app.request_cognition("How many spares?", interaction=CONSOLE_DIALOGUE)
            query.assert_awaited_once()
            self.assertIn(q.TOOL.name, backend.requests[0][1])
            self.assertEqual(backend.requests[-1][1], ())
            self.assertIn(q.GUIDANCE, backend.requests[-1][0])
            backend.calls.append((q.TOOL.name, {}))
            with patch.object(q, "current", return_value=False):
                answer = await app.request_cognition("Check again", interaction=CONSOLE_DIALOGUE)
                self.assertIn("no longer available", answer)
