"""Operator dialogue recovery with a larger, instance-specific budget."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cli import parse_launch_arguments
from embodied_runtime.cognition import CognitionToolCall
from embodied_runtime.console import RuntimeConsole
from embodied_runtime.conversation_history import NewConversationTurn, SQLiteConversationHistoryStore
from embodied_runtime.conversation_history.tools import execute_history_tool
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.interaction import CONSOLE_DIALOGUE, InteractionChannel
from embodied_runtime.jobs import FilesystemJobWorkspaceStore, SQLiteJobStore
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile
from tests.test_conversation_history import NOW
from tests.test_job_result_retrieval import ScriptedBackend, Platform


EXPANDED = OperatorLimits(history_chars=32000, excerpt_chars=2000,
                          workspace_read_chars=16000, operator_acquisitions=6)


class OperatorLimitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "history.sqlite3"

    def test_launch_validation(self):
        with patch.dict("os.environ", {
            "EMBODIED_HISTORY_CHARS": "32000", "EMBODIED_EXCERPT_CHARS": "2000",
            "EMBODIED_WORKSPACE_READ_CHARS": "16000", "EMBODIED_OPERATOR_ACQUISITIONS": "6",
        }):
            self.assertEqual(parse_launch_arguments([])[1].operator_limits, EXPANDED)
        for bad in ("0", "7", "true", "3.5", " 6"):
            with self.assertRaises(ValueError):
                OperatorLimits.from_environment({"EMBODIED_OPERATOR_ACQUISITIONS": bad})
        self.assertEqual(OperatorLimits.from_environment({}).operator_acquisitions, 2)

    def append(self, store, text):
        return store.append(NewConversationTurn(
            "old", NOW, InteractionChannel.CONSOLE, "proposal", text))

    def test_restart_search_and_page_without_expanding_automatic_context(self):
        store = SQLiteConversationHistoryStore(self.path, limits=EXPANDED)
        text = "\x01" * 9000 + " inventory " + "ü" * 1000
        self.append(store, text)
        store.close()
        store = SQLiteConversationHistoryStore(self.path, limits=EXPANDED)
        self.addCleanup(store.close)
        record, = store.select_prior_session("new", InteractionChannel.CONSOLE)
        self.assertEqual(len(record.assistant_text), 2000)
        self.assertEqual(store.search("inventory")["matches"][0]["record_ref"], "CONV1")
        self.assertEqual(store.inspect_request("CONV1")["dialogue"][0]["assistant_retained_chars"], len(text))
        collected = ""
        while True:
            call = CognitionToolCall("read_response", json.dumps(
                {"record_ref": "CONV1", "offset_chars": len(collected)}))
            output = execute_history_tool(store, None, call).output
            self.assertLessEqual(len(output), 12000)
            result = json.loads(output)
            self.assertFalse(result["archive_truncated"])
            self.assertTrue(result["assistant"])
            collected += result["assistant"]
            self.assertEqual(result["next_offset_chars"], len(collected))
            if not result["has_more"]:
                break
        self.assertEqual(collected, text)

    async def test_save_original_alongside_draft_after_restart(self):
        store = SQLiteConversationHistoryStore(self.path)
        self.append(store, "x" * 2001)
        store.close()
        store = SQLiteConversationHistoryStore(self.path, limits=EXPANDED)
        text = "  # Proposal\n" + "ç" * 4000 + "a" * 5000 + "\n"
        self.append(store, text)
        self.append(store, "x" * 17000)
        store.close()
        jobs = SQLiteJobStore(self.root / "jobs.sqlite3")
        jobs.create_job("Inventory")
        workspace = FilesystemJobWorkspaceStore(self.root / "work", limits=EXPANDED)
        workspace.write(1, "proposal.md", "create", "draft")
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(), ApplicationOptions(),
            platform_provider=Platform(), job_store=jobs, job_workspace_store=workspace,
            conversation_history_store=SQLiteConversationHistoryStore(self.path))
        await app.start()
        self.addAsyncCleanup(app.stop)
        console = RuntimeConsole(app)
        self.assertIn("CONV2", console.execute("job responses")[0])
        for ref in ("CONV1", "CONV999", "CONV3"):
            response = console.execute(f"job save-response JOB1 {ref} original.md")[0]
            self.assertNotIn("Saved", response)
        console.execute("job save-response JOB1 CONV2 proposal.md")
        self.assertEqual(workspace.read(1, "proposal.md").content, "draft")
        result = console.execute("job save-response JOB1 CONV2 original.md")[0]
        self.assertIn("Saved CONV2", result)
        artifact = workspace.read(1, "original.md")
        self.assertEqual(artifact.content, text)
        self.assertIn(artifact.content_version, result)

    async def test_six_record_reads_then_no_acquisitions(self):
        store = SQLiteConversationHistoryStore(self.path, limits=EXPANDED)
        for index in range(6):
            self.append(store, f"answer {index}")
        backend = ScriptedBackend([
            ("read_response", {"record_ref": f"CONV{i}", "offset_chars": 0})
            for i in range(1, 7)])
        app = RobotApplication(
            RobotProfile("test", "Test"), VirtualHardwareBackend(), ApplicationOptions(),
            platform_provider=Platform(), cognition_backend=backend, operator_limits=EXPANDED,
            conversation_history_store=store)
        await app.start()
        self.addAsyncCleanup(app.stop)
        await app.request_cognition("Compare the answers", interaction=CONSOLE_DIALOGUE)
        self.assertEqual(len(backend.requests), 7)
        self.assertEqual(backend.results[-1]["assistant"], "answer 5")
        self.assertNotIn("inspect_self", backend.requests[2][1])
        self.assertNotIn("read_response", backend.requests[-1][1])
        self.assertIn("acquisitions_remaining: 0", backend.requests[-1][0])
