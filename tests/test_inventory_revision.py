from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from embodied_runtime.jobs import FilesystemJobWorkspaceStore
from embodied_runtime.jobs.inventory_revision import MAX_SOURCE, PATH, prepare, snapshot


class RevisionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ws = FilesystemJobWorkspaceStore(root)
        self.text = "é" * 16001 + "\n"
        self.ws.write(8, PATH, "create", self.text)
        self.version = sha256(self.text.encode()).hexdigest()
        job = NS(id=8, enabled=True, target="agent:cog")
        self.current = NS(job=job, run=NS(job_id=8, id=46),
                          task=NS(id="11111111-1111-4111-8111-111111111111"))
        self.binding = (self.current, object(), object())
        self.app = NS(profile=NS(identifier="cog"), jobs=NS(get_job=lambda i: job),
                      job_workspaces=self.ws, _current_job_workspace_authority=Mock(
                          return_value=self.binding))

    def test_shared_vector(self):
        frame = prepare(self.app, self.binding, self.version)
        header, data = frame.split(b"\n", 1)
        self.assertEqual(json.loads(header)["size"], len(data))
        self.assertEqual(data, self.text.encode())
        self.assertEqual(sha256(frame).hexdigest(), "4e8d8744c2561659e5aff6c9115833c35ce87b9edde40ea2a773190cd115d0b3")

    def test_changed_second_page(self):
        first = self.ws.read(8, PATH)
        self.assertTrue(first.truncated)
        self.ws.write(8, PATH, "upsert", "a" * 16002)
        second = self.ws.read(8, PATH, offset_chars=16000)
        for tail in (second, replace(second, content_version=self.version)):
            with self.assertRaises(ValueError):
                snapshot(NS(read=Mock(side_effect=[first, tail])), self.version)

    def test_size_limit_in_bytes(self):
        data = "é" * (MAX_SOURCE // 2 + 1)
        self.ws.write(8, PATH, "upsert", data)
        with self.assertRaises(ValueError):
            snapshot(self.ws, sha256(data.encode()).hexdigest())

    def test_stopped_after_read(self):
        self.app._current_job_workspace_authority.side_effect = [self.binding, RuntimeError()]
        with self.assertRaises(RuntimeError):
            prepare(self.app, self.binding, self.version)

    def test_wrong_owner(self):
        self.current.job.id = 22
        with self.assertRaises(ValueError):
            prepare(self.app, self.binding, self.version)
