"""Synthetic read continuity at the local console boundary."""
import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime import inventory_query as q
from tests.test_inventory_query import response


class Projection(unittest.TestCase):
    def setUp(self):
        now = self.now = int(time.time())
        self.g = dict(version=q.PROJECTED, grant=str(uuid4()), issued=now, expires=now+3600,
                      host=socket.gethostname(), boot="test", caller="cog", channel="console",
                      dataset="lab-synthetic", contract=q.CONTRACT, source=q.SOURCE,
                      adapter=q.ADAPTER, limit=10, store=str(uuid4()))
        self.s = dict(grant=self.g["grant"], generation=str(uuid4()), snapshot_at=now,
                      snapshot_sha256="a"*64, store=self.g["store"], revision=1)
        self.enterContext(patch.object(Path, "read_text", return_value="test"))
        self.enterContext(patch.object(q, "descriptor",
                                     side_effect=lambda name: self.g if name == "standing.json" else self.s))

    def test_metadata_and_reply(self):
        with patch.object(q, "check_generation"):
            p = dict(q.window(), request_id=str(uuid4()))
            raw = response(p) | {k: p[k] for k in q.headers(p)}
            def review(msg):
                return q.review(json.dumps(msg).encode(), p, self.now, self.now)
            result = review(raw)
            self.assertEqual(result["units"], 12)
            self.assertFalse(set(q.headers(p)) & result.keys())
            for bad in (dict(store=str(uuid4())), dict(revision=True), dict(revision=2),
                        dict(version=q.WINDOW), dict(generation=str(uuid4()))):
                with self.assertRaises(ValueError):
                    review(raw | bad)
            for bad in (dict(revision=True), dict(revision=-1), dict(revision=2**53),
                        dict(store=str(uuid4())), dict(extra=1)):
                with patch.dict(self.s, bad), self.assertRaises(ValueError):
                    q.window()
            with patch.dict(self.g, version=q.WINDOW), self.assertRaises(ValueError):
                q.window()

    @unittest.skipUnless(os.name == "posix", "local Unix identity checks")
    def test_marker_loss_or_replacement(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = root / "projection"
        folder.mkdir()
        link = folder / "current"
        link.symlink_to(self.s["generation"])
        original = Path.lstat
        def owner(path):
            fields = list(original(path))
            fields[4] = 0 if path == root else 12345
            return os.stat_result(fields)
        with patch.object(q, "INTAKE", root), patch.object(Path, "lstat", owner), \
                patch.object(q, "identities", return_value=12346), \
                patch("pwd.getpwnam") as account, patch.object(os, "geteuid", return_value=12347):
            account.return_value.pw_uid = 12345
            q.window()
            link.unlink()
            with self.assertRaises(FileNotFoundError):
                q.window()
            link.symlink_to(str(uuid4()))
            with self.assertRaises(ValueError):
                q.window()
