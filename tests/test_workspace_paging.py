"""Offline long-document replay through both operator and bound Job offers."""
from pathlib import Path
import tempfile
import unittest

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, SQLiteJobStore
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile
from tests.test_workspace_cognition import Platform, ScriptedBackend


class Reader(ScriptedBackend):
    def __init__(self, calls):
        super().__init__(calls)
        self.offers = []

    async def respond(self, message, **kwargs):
        self.offers.extend(t.parameters for t in kwargs['tools'] if t.name == 'workspace_range')
        return await super().respond(message, **kwargs)


class WorkspacePaging(unittest.IsolatedAsyncioTestCase):
    async def setup_reader(self, limit, calls, text, *, store_limit=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        limits = OperatorLimits(workspace_read_chars=limit)
        store = FilesystemJobWorkspaceStore(
            root / 'work', limits=OperatorLimits(workspace_read_chars=store_limit or limit))
        db = SQLiteJobStore(root / 'jobs.db')
        db.create_job('Development')
        store.write(1, 'roadmap.md', 'create', text)
        reader = Reader(calls)
        app = RobotApplication(RobotProfile('test', 'Test'), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=True), platform_provider=Platform(),
            operator_limits=limits, cognition_backend=reader, job_store=db, job_workspace_store=store)
        await app.start()
        self.addAsyncCleanup(app.stop)
        return app, reader, store

    async def test_offered_limit_and_unicode_tail(self):
        for limit in (16000, 8000, 32000):
            for bound in (True, False):
                with self.subTest(limit=limit, bound=bound):
                    text = '☀' * limit + '要' * min(limit, 9332)
                    args = {} if bound else {'job': 'JOB1'}
                    calls = [
                        ('workspace_read', dict(args, path='roadmap.md', offset_chars=0)),
                        ('workspace_range', dict(args, path='roadmap.md', offset_chars=limit,
                                                 max_chars=limit)),
                    ]
                    app, reader, store = await self.setup_reader(limit, calls, text)
                    if bound:
                        app.start_job_run(1)
                        await app.work_current_job_once()
                    else:
                        await app.request_cognition('Review the roadmap')
                    self.assertTrue(reader.offers)
                    for schema in reader.offers:
                        self.assertEqual(schema['properties']['max_chars']['maximum'], limit)
                        self.assertEqual('job' in schema['properties'], not bound)
                    first, tail = reader.results
                    page = first['artifact']
                    self.assertTrue(page['truncated'])
                    self.assertEqual(tail['offset_chars'], page['next_offset_chars'])
                    self.assertEqual(page['content_version'], tail['content_version'])
                    self.assertEqual(page['content'] + tail['content'], text)
                    self.assertFalse(tail['truncated'])
                    self.assertEqual(store.read(1, 'roadmap.md').content_version, page['content_version'])

    async def test_oversize_then_corrected_read(self):
        app, reader, _ = await self.setup_reader(16000, [
            ('workspace_range', dict(path='roadmap.md', offset_chars=16000, max_chars=n))
            for n in (16001, 16000)], 'a' * 16000 + 'tail')
        app.start_job_run(1)
        await app.work_current_job_once()
        rejected, recovered = reader.results
        self.assertEqual(rejected['reason'], 'invalid_max_chars')
        self.assertEqual(rejected['configured_page_chars'], 16000)
        self.assertEqual(recovered['content'], 'tail')

    async def test_changed_document_never_returns_mixed_tail(self):
        from unittest.mock import patch
        for bound in (True, False):
            for tool in ('workspace_range', 'workspace_read'):
                with self.subTest(bound=bound, tool=tool):
                    args = {} if bound else {'job': 'JOB1'}
                    args['path'] = 'roadmap.md'
                    size = {'max_chars': 10} if tool == 'workspace_range' else {}
                    app, reader, store = await self.setup_reader(8000, [
                        ('workspace_read', dict(args, offset_chars=0)),
                        (tool, dict(args, offset_chars=8000, **size)),
                    ], 'A' * 8001)
                    read = store.read
                    def change_before_tail(job, path, offset_chars=0, max_chars=None):
                        if offset_chars:
                            store.write(job, path, 'replace', 'B' * 8000 + 'new tail')
                        return read(job, path, offset_chars, max_chars)
                    with patch.object(store, 'read', side_effect=change_before_tail):
                        if bound:
                            app.start_job_run(1)
                            await app.work_current_job_once()
                        else:
                            await app.request_cognition('Review the roadmap')
                    first, tail = reader.results
                    self.assertIn('next_offset_chars', first['paging'])
                    self.assertEqual(tail['status'], 'rejected')
                    self.assertEqual(tail['reason'], 'workspace_version_changed')
                    self.assertNotIn('new tail', str(tail))
                    self.assertEqual(store.read(1, 'roadmap.md', 8000).content, 'new tail')

    async def test_malformed_range_is_bounded_and_diagnostic(self):
        for offset, size, reason in ((0, True, 'invalid_max_chars'), (0, 0, 'invalid_max_chars'),
                                     (False, 2, 'invalid_read_offset'), (-1, 2, 'invalid_read_offset'),
                                     (6, 2, 'invalid_read_offset')):
            with self.subTest(offset=offset, size=size):
                app, reader, _ = await self.setup_reader(8000, [
                    ('workspace_range', dict(job='JOB1', path='roadmap.md',
                                             offset_chars=offset, max_chars=size))
                ], 'short')
                with self.assertLogs('embodied_runtime.app', level='INFO') as logs:
                    await app.request_cognition('Review the roadmap')
                self.assertEqual(reader.results[0]['reason'], reason)
                self.assertIn('reason=' + reason, str(logs.output))
                self.assertNotIn('content', reader.results[0])

    async def test_narrower_limit_and_distinct_job_versions(self):
        for configured, storage in ((8000, 32000), (32000, 8000)):
            app, reader, store = await self.setup_reader(configured, [
                ('workspace_read', dict(job='JOB1', path='roadmap.md', offset_chars=0)),
                ('workspace_range', dict(job='JOB2', path='roadmap.md', offset_chars=8000, max_chars=5)),
            ], 'A' * 8001, store_limit=storage)
            app.jobs.create_job('Other')
            store.write(2, 'roadmap.md', 'create', 'B' * 8000 + 'other')
            await app.request_cognition('Compare the roadmaps')
            self.assertEqual(reader.offers[0]['properties']['max_chars']['maximum'], 8000)
            self.assertEqual(reader.results[0]['artifact']['next_offset_chars'], 8000)
            self.assertEqual(reader.results[1]['content'], 'other')
