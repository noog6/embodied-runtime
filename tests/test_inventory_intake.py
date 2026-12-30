import asyncio
import hashlib
import json
import os
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime import inventory_intake as i
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.console_server import CommandState, LocalConsoleServer

COMMAND = 'inventory receive 4 "ESP32 boards" "Blue drawer"'


class Intake(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key = uuid4().hex
        self.lot = str(uuid4())
        self.grant = dict(store=str(uuid4()), grant=str(uuid4()), release="a"*64)
        _, self.payload = i.parse(COMMAND, self.key)
        self.req = dict(**self.grant, dataset=i.DATASET, contract=i.CONTRACT, origin=self.key,
                        payload=self.payload)
        raw = json.dumps(self.payload, sort_keys=True, separators=(",", ":")).encode()
        self.reply = dict(**self.grant, dataset=i.DATASET, contract=i.CONTRACT, origin=self.key,
                          revision=1, recorded_release="a"*64, lot=self.lot, status="recorded",
                          digest=hashlib.sha256(raw).hexdigest())

    async def test_server_origin(self):
        app = SimpleNamespace(profile=SimpleNamespace(identifier="cog"))
        console = RuntimeConsole(app, process_owning=False)
        server = LocalConsoleServer(console, None)
        state = CommandState(self.key)
        with patch.object(i, "execute", return_value="received") as call:
            await server._execute(state, COMMAND)
            call.assert_awaited_once_with("cog", COMMAND, self.key)
            self.assertEqual(state.response, "received")
            await console.execute_async(COMMAND)
            server.legacy = True
            await server._execute(CommandState(uuid4().hex), COMMAND)
            call.assert_awaited_once()

    async def test_only_explicit(self):
        with patch.object(i, "authority", side_effect=AssertionError):
            for cmd in ("ask "+COMMAND, COMMAND+" please", "inventory receive 1",
                        COMMAND.replace(" 4 ", " -4 "), COMMAND.replace(" 4 ", " 1.5 "),
                        COMMAND.replace(" 4 ", " 1001 "), COMMAND+"\n", COMMAND+" additional fake",
                        'inventory receive 1 " " "A"', 'inventory receipt x'):
                self.assertEqual(await i.execute("cog", cmd, self.key), i.USAGE)
            self.assertIn("unavailable", await i.execute("mira", COMMAND, self.key))
        with patch.object(i, "authority", side_effect=FileNotFoundError()):
            self.assertIn("unverified", await i.execute("cog", COMMAND, self.key))

    def test_review(self):
        self.assertIn("Recorded 4 units", i.review(self.reply, self.req))
        for change in (dict(revision=True), dict(origin=uuid4().hex), dict(grant="x"),
                       dict(dataset="live"), dict(release="b"*64), dict(digest="b"*64),
                       dict(lot="x"), dict(path="private"), dict(status="ok")):
            with self.assertRaises(ValueError):
                i.review(self.reply | change, self.req)
        reply = {k:v for k,v in self.req.items() if k!="payload"}
        self.assertIn("another shipment", i.review(reply | dict(status="confirm_additional",
                                                               lot=self.lot), self.req))
        self.assertEqual(i.parse(COMMAND+" additional "+self.lot, self.key)[1]["additional"], self.lot)

    async def test_peer_timeout_and_cancel(self):
        loop = asyncio.get_running_loop()
        for error in (TimeoutError, asyncio.CancelledError, None):
            a,b = socket.socketpair()
            with a,b,patch.object(i, "authority", return_value=(self.grant, os.getuid()+int(error is None))), \
                    patch.object(loop, "sock_connect"), patch.object(socket, "socket", return_value=a), \
                    patch.object(loop, "sock_recv", side_effect=error) as read:
                if error is asyncio.CancelledError:
                    with self.assertRaises(asyncio.CancelledError):
                        await i.execute("cog", COMMAND, self.key)
                else:
                    self.assertIn("unverified", await i.execute("cog", COMMAND, self.key))
                    if error is None:
                        read.assert_not_called()
