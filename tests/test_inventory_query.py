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

    def test_window_binding(self):
        from pathlib import Path
        now = int(time.time())
        g = dict(version=q.WINDOW, grant=str(uuid4()), issued=now, expires=now+3600,
                 host=socket.gethostname(), boot="test", caller="cog", channel="console",
                 dataset="lab-synthetic", contract=q.CONTRACT, source=q.SOURCE,
                 adapter=q.ADAPTER, limit=10)
        s = dict(grant=g["grant"], generation=str(uuid4()), snapshot_at=now, snapshot_sha256="a"*64)
        with patch.object(Path, "read_text", return_value="test"), patch.object(q, "descriptor",
                side_effect=lambda name: g if name == "standing.json" else s):
            p = q.window()
            for change in (dict(limit=True), dict(limit=11), dict(host="wrong"), dict(boot="other"),
                           dict(channel="sms"), dict(caller="mira"), dict(expires=now+3601),
                           dict(dataset="live"), dict(source="a"*64)):
                with patch.dict(g, change), self.assertRaises(ValueError):
                    q.window()
            with patch.object(time, "time", return_value=now+300), self.assertRaises(ValueError):
                q.window()
            bound = dict(p, request_id=str(uuid4()))
            header = {k: bound[k] for k in ("version", "generation", "grant")}
            good = response(bound) | header
            self.assertEqual(q.review(json.dumps(good).encode(), bound, now, now)["units"], 12)
            for key in header:
                with self.assertRaises(ValueError):
                    q.review(json.dumps(good | {key: str(uuid4())}).encode(), bound, now, now)

    async def test_duplicate_and_revoke_at_return(self):
        from embodied_runtime.cognition import CognitionToolCall

        class Duplicate(ScriptedBackend):
            async def respond(self, message, **kw):
                first = bool(self.calls)
                result = await super().respond(message, **kw)
                if first:
                    await kw["tool_executor"](CognitionToolCall(q.TOOL.name, "{}"))
                return result

        backend = Duplicate([(q.TOOL.name, {})], final="Synthetic count 12")
        app = RobotApplication(RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
                               ApplicationOptions(initiative_enabled=False),
                               platform_provider=Platform(), cognition_backend=backend)
        await app.start()
        state = [True]
        finish = app._finish_operator_episode

        async def close(*args):
            await finish(*args)
            state[0] = False

        with patch.object(q, "offer", return_value=permit()), patch.object(app, "_finish_operator_episode", close), \
                patch.object(q, "current", side_effect=lambda p: state[0]), \
                patch.object(q, "query", return_value={"status":"ok", "units":12, "distinct_ids":3}) as query:
            answer = await app.request_cognition("How many?", interaction=CONSOLE_DIALOGUE)
            query.assert_awaited_once()
            self.assertIn("no longer available", answer)
            self.assertNotIn("12", answer)
