"""Offline checks for opt-in prompt measurements and usage attribution."""

import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from embodied_runtime.cognition import cache_diagnostics as cache
from embodied_runtime.cognition.openai_responses import OpenAIResponsesBackend
from embodied_runtime.observability import RunObservability
from embodied_runtime.pricing import BUILT_IN_PRICING
from scripts.measure_prompt_cache import measure
from tests.test_cognition import FakeResponses
from tests.test_openai_compatible import CONFIG, FakeCompletions, client, response
from embodied_runtime.cognition.openai_compatible import OpenAICompatibleBackend


class CacheDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EMBODIED_CACHE_DIAGNOSTICS="1"))

    def test_section_and_tool_differences_are_bounded_and_private(self):
        probe = cache.CacheDiagnostics()
        secret = "private text" * 20
        first = cache.join_sections("operator", [("startup", secret), ("clock", "abc")])
        second = cache.join_sections("operator", [("startup", secret), ("clock", "xyz")])
        self.assertIsNone(probe.begin("prewarm", secret, []))
        one = probe.begin("initial", first, [{"name": "private tool"}])
        probe.begin("continuation", "other", [])
        two = probe.begin("initial", second, [])
        self.assertEqual(two["compared_to"], one["sample"])
        self.assertTrue(two["tools_changed"])
        self.assertEqual(two["prefix_chars_min"], 192)
        self.assertEqual(two["first_difference"], "clock")
        self.assertEqual(two["unchanged_chars"], len(secret))
        self.assertEqual(two["changed_chars"], 5)
        self.assertNotIn("private", repr([one, two, probe.previous]))
        large = "x" * 100000
        probe.begin("initial", large, [])
        self.assertEqual(probe.begin("initial", large, [])["prefix_chars_min"], 65536)
        self.assertIsNone(probe.begin("initial", first, [object()]))

    async def test_explicit_zero_missing_and_positive_counts_match_observability(self):
        def result(**details):
            usage = SimpleNamespace(input_tokens=100, output_tokens=10, total_tokens=110,
                                    input_tokens_details=SimpleNamespace(**details))
            return SimpleNamespace(output=[], output_text="done", usage=usage)

        fake = FakeResponses(results=[result(cached_tokens=0, cache_write_tokens=90),
                                      result(cached_tokens=80, cache_write_tokens=10),
                                      result()])
        observed = RunObservability(pricing=BUILT_IN_PRICING)
        backend = OpenAIResponsesBackend(client=SimpleNamespace(responses=fake),
                                         model="gpt-6.1-sol", observability=observed)
        with self.assertLogs(cache.LOGGER, "INFO") as logs:
            for _ in range(2):
                await backend.respond("private input", instructions="secret")
            metrics = observed.snapshot()["metrics"]
            await backend.respond("private input", instructions="secret")
        self.assertNotIn("private", str(logs.output))
        self.assertNotIn("secret", str(logs.output))
        first, second, third = [json.loads(r.getMessage()[8:]) for r in logs.records]
        self.assertEqual(first["read_tokens"], 0)
        self.assertEqual(second["ordinary_tokens"], 10)
        self.assertEqual(second["estimated_usd"],
                         dict(read="0.000008", write="0.000025", ordinary="0.00002", output="0.0001"))
        for key in ("read_tokens", "write_tokens", "ordinary_tokens", "estimated_usd"):
            self.assertIsNone(third[key])
        self.assertEqual((metrics["cached_input_tokens"], metrics["cache_write_tokens"]), (80, 100))
        self.assertIsNone(observed.snapshot()["provider_usage"][0]["cached_input_tokens"])

    async def test_compatible_preserves_omitted_write_and_request(self):
        fake = FakeCompletions(response())
        backend = OpenAICompatibleBackend(config=CONFIG, client=client(fake))
        with self.assertLogs(cache.LOGGER, "INFO") as logs:
            await backend.respond("hello", instructions="private")
        data = json.loads(logs.records[0].getMessage()[8:])
        self.assertEqual(data["read_tokens"], 2)
        self.assertIsNone(data["write_tokens"])
        self.assertIsNone(data["estimated_usd"])
        self.assertEqual(fake.requests[0]["messages"][0]["content"], "private")

    async def test_offline_harness_totals_and_stage_progression(self):
        with self.assertLogs(cache.LOGGER, "INFO") as logs:
            await measure()
        rows = [json.loads(r.getMessage()[8:]) for r in logs.records]
        self.assertEqual(len(rows), 6)
        for row in rows:
            self.assertEqual(row["instruction_chars"], sum(row["sections"].values()))
            self.assertIn("startup", row["sections"])
            self.assertIsNone(row["estimated_usd"])
        self.assertIn("evidence", rows[1]["changed_sections"])
        self.assertTrue(rows[2]["tools_changed"])

    async def test_off_by_default_and_wire_text_unchanged(self):
        os.environ["EMBODIED_PROMPT_CACHE"] = "provider-default"
        calls = []
        for flag in ("0", "1"):
            os.environ["EMBODIED_CACHE_DIAGNOSTICS"] = flag
            fake = FakeResponses()
            backend = OpenAIResponsesBackend(client=SimpleNamespace(responses=fake))
            self.assertEqual(backend._cache is None, flag == "0")
            text = cache.join_sections("operator", [("startup", "a"), ("clock", "b")])
            await backend.respond("hello", instructions=text)
            self.assertIs(type(fake.calls[0]["instructions"]), str)
            calls.append(fake.calls)
        self.assertEqual(calls[0], calls[1])
