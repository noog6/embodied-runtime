"""Offline coverage for cache controls and simultaneous Job measurements."""

import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.attachments import ImageAttachment
from embodied_runtime.cognition import CognitionError, CognitionToolDefinition, CognitionToolResult
from embodied_runtime.cognition import cache_diagnostics as cache, prompt_cache
from embodied_runtime.cognition.factory import validate_cognition_configuration
from embodied_runtime.cognition.openai_responses import OpenAIResponsesBackend
from embodied_runtime.config import ConfigurationError, OpenAICompatibleConfig
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.jobs import SQLiteJobStore
from embodied_runtime.profile import RobotProfile
from tests.test_cognition import FakeResponses, StaticPlatform
from tests.test_job_concurrent_slots import ConcurrentBackend
from tests.test_workspace_images import raster


def operator(power="voltage"):
    context = cache.join_sections("context", [
        ("startup", "charter"), ("identity", "robot"), ("power", power),
        ("history", "private\n\nOperator episode policy")])
    return cache.join_sections("operator", [
        ("context", context), ("policy", "rules"), ("budget", "two"),
        ("capabilities", "guidance"), ("jobs", "job title"), ("evidence", "report")])


class PromptCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EMBODIED_PROMPT_ORDER="stable-first",
                                     EMBODIED_PROMPT_CACHE="explicit",
                                     EMBODIED_CACHE_DIAGNOSTICS="0"))

    def backend(self, responses):
        return OpenAIResponsesBackend(model="gpt-6.1-sol", client=SimpleNamespace(responses=responses))

    async def test_unconfigured_mira_uses_stable_prefix_without_diagnostics(self):
        for key in ("EMBODIED_PROMPT_ORDER", "EMBODIED_PROMPT_CACHE",
                    "EMBODIED_CACHE_DIAGNOSTICS", "OPENAI_BASE_URL"):
            os.environ.pop(key, None)
        fake = FakeResponses()
        backend = self.backend(fake)
        self.assertIsNone(backend._cache)
        await backend.respond("hello", instructions=operator())
        call = fake.calls[0]
        block = call["input"][0]["content"][0]
        self.assertEqual(block["text"], "charter\n\nrules\n\nguidance\n\nrobot")
        self.assertEqual(block["prompt_cache_breakpoint"], {"mode": "explicit"})
        self.assertEqual(call["extra_body"]["prompt_cache_options"]["mode"], "explicit")

    def test_automatic_mode_respects_provider_and_endpoint(self):
        os.environ.pop("EMBODIED_PROMPT_CACHE")
        os.environ.pop("OPENAI_BASE_URL", None)
        for backend, model in (("openai-compatible", "gpt-6.1-sol"), ("openai-responses", "gpt-4o")):
            self.assertEqual(prompt_cache.mode(backend, model), "provider-default")
        os.environ["OPENAI_BASE_URL"] = "https://example.invalid/v1"
        self.assertEqual(prompt_cache.mode("openai-responses", "gpt-6.1-sol"), "provider-default")

    def test_original_and_stable_order_preserve_all_blocks(self):
        with patch.dict(os.environ, EMBODIED_PROMPT_ORDER="original"):
            original = operator()
        stable = operator()
        self.assertCountEqual(original.split("\n\n"), stable.split("\n\n"))
        self.assertEqual(len(original), len(stable))
        self.assertEqual(original[:cache.boundary(original)], "charter\n\nrobot")
        self.assertEqual(stable[:cache.boundary(stable)], "charter\n\nrules\n\nguidance\n\nrobot")
        self.assertEqual(stable[cache.boundary(stable):], original[cache.boundary(original):]
                         .replace("\n\nrules", "").replace("\n\nguidance", ""))
        self.assertEqual(sum(size for _, size in stable.sections), len(stable))

    def test_no_startup_and_untrusted_stage_content(self):
        context = cache.join_sections("context", [("identity", "robot"), ("power", "live")])
        for label in ("acquisition", "job_outcome"):
            result = cache.join_stage(label, (context, "private", "fixed", "observed"), policy_index=2)
            self.assertEqual(result, "fixed\n\nrobot\n\nlive\n\nprivate\n\nobserved")
            self.assertEqual(result[:cache.boundary(result)], "fixed\n\nrobot")

    async def test_explicit_wire_with_and_without_diagnostics(self):
        for flag in ("0", "1"):
            os.environ["EMBODIED_CACHE_DIAGNOSTICS"] = flag
            fake = FakeResponses()
            backend = self.backend(fake)
            await backend.respond("question", instructions=operator())
            await backend.respond("next", instructions=operator("changed"),
                                  image_attachments=[ImageAttachment("image/jpeg", raster())])
            first, second = fake.calls
            for request in fake.calls:
                self.assertNotIn("instructions", request)
                self.assertEqual(request["extra_body"], {"prompt_cache_options": {"mode": "explicit"}})
                self.assertEqual([m["role"] for m in request["input"]], ["developer", "developer", "user"])
                self.assertEqual(json.dumps(request).count("prompt_cache_breakpoint"), 1)
            self.assertEqual(first["input"][0], second["input"][0])
            self.assertIn("changed", second["input"][1]["content"])
            self.assertEqual(first["input"][2]["content"], "question")
            self.assertIn("data:image/jpeg", repr(second["input"][2]))

    async def test_tool_continuation_is_fresh_and_no_replay(self):
        call = SimpleNamespace(type="function_call", name="effect", call_id="42", arguments="{}")
        fake = FakeResponses(results=[SimpleNamespace(id="one", output=[call])])
        executor = AsyncMock(return_value=CognitionToolResult('{"status":"applied"}'))
        await self.backend(fake).respond(
            "request", instructions=operator("before"),
            tools=[CognitionToolDefinition("effect", "effect", {
                "type": "object", "properties": {}, "required": [], "additionalProperties": False})],
            tool_executor=executor, refreshed_instructions=lambda: operator("after"))
        executor.assert_awaited_once()
        initial, final = fake.calls
        self.assertEqual(final["previous_response_id"], "one")
        self.assertEqual(final["tool_choice"], "none")
        self.assertEqual(final["input"][0]["call_id"], "42")
        self.assertIn("after", final["input"][1]["content"])
        self.assertNotIn("before", repr(final))
        self.assertNotIn("charter", repr(final))
        self.assertNotIn("prompt_cache_breakpoint", repr(final))
        self.assertEqual(final["extra_body"], initial["extra_body"])

    async def test_default_and_disabled_keep_input_and_authority(self):
        for mode in ("provider-default", "disabled"):
            os.environ["EMBODIED_PROMPT_CACHE"] = mode
            fake = FakeResponses()
            await self.backend(fake).respond("message", instructions=operator())
            request, = fake.calls
            self.assertEqual(request["input"], "message")
            self.assertEqual(request["instructions"], operator())
            self.assertEqual("extra_body" in request, mode == "disabled")
            self.assertNotIn("prompt_cache_breakpoint", repr(request))

    async def test_rejected_cache_options_are_never_retried(self):
        fake = FakeResponses(error=ValueError("bad request"))
        with self.assertRaises(CognitionError):
            await self.backend(fake).respond("message", instructions=operator())
        self.assertEqual(len(fake.calls), 1)

    def test_reject_unsupported_or_mistyped_options(self):
        for backend, model in (("openai-compatible", "gpt-6.1-sol"), ("openai-responses", "gpt-4o")):
            with self.assertRaises(ConfigurationError):
                validate_cognition_configuration(backend, model, OpenAICompatibleConfig())
        for name in ("EMBODIED_PROMPT_CACHE", "EMBODIED_PROMPT_ORDER"):
            with patch.dict(os.environ, {name: "typo"}), self.assertRaises(ConfigurationError):
                self.backend(FakeResponses())

    def test_step_and_run_comparisons(self):
        os.environ["EMBODIED_CACHE_DIAGNOSTICS"] = "1"
        probe = cache.CacheDiagnostics()

        def sample(run, step):
            token = cache.JOB_SAMPLE.set((16, run))
            try:
                text = cache.join_stage("acquisition", ("current", "private"), step=step)
                return probe.begin("initial", text, [])
            finally:
                cache.JOB_SAMPLE.reset(token)

        sample(101, 1)
        sample(101, 2)
        self.assertNotIn("same_job", sample(101, 1))
        self.assertEqual(sample(102, 2)["same_job"]["compared_to"], 2)
        self.assertEqual(sample(102, 1)["same_job"]["compared_to"], 3)

    async def test_real_overlapping_job_contexts_are_isolated(self):
        os.environ["EMBODIED_CACHE_DIAGNOSTICS"] = "1"
        probe = cache.CacheDiagnostics()
        rows = []

        class MeasuringBackend(ConcurrentBackend):
            async def respond(self, message, **kwargs):
                await asyncio.sleep(0)
                rows.append(probe.begin("initial", kwargs["instructions"], []))
                return await super().respond(message, **kwargs)

        folder = self.enterContext(TemporaryDirectory())
        store = SQLiteJobStore(Path(folder) / "test.sqlite3")
        app = RobotApplication(RobotProfile("test", "Test"), VirtualHardwareBackend(),
                               ApplicationOptions(initiative_enabled=True, jobs_max_concurrent_work=2),
                               platform_provider=StaticPlatform(), cognition_backend=MeasuringBackend(),
                               job_store=store)
        await app.start()
        self.addAsyncCleanup(app.stop)
        jobs = [store.create_job(name) for name in ("first", "second")]
        for _ in range(2):
            bindings = [app.start_job_run(job.id) for job in jobs]
            await asyncio.gather(*(app.work_job_run_once(b.run.id) for b in bindings))
        self.assertIsNone(cache.JOB_SAMPLE.get())
        self.assertEqual(len(rows), 8)
        for row in rows[4:]:
            previous = rows[row["same_job"]["compared_to"] - 1]
            self.assertEqual(previous["job_id"], row["job_id"])
            self.assertEqual(previous["family"], row["family"])
            self.assertNotEqual(previous["run_id"], row["run_id"])
