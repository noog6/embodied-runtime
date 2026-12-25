"""Synthetic provider only. Exercise the actual history, restart and continuation paths."""

import asyncio
import unittest

from embodied_runtime.app import JOB_OUTCOME_EVALUATION_REQUEST
from embodied_runtime.benchmarks import commitment as base, commitment_followup as follow
from embodied_runtime.benchmarks.runner import render_report, run_benchmark, run_trial
from embodied_runtime.jobs.assignments import GOAL_PLAN
from tests.test_commitment_benchmark import DONE, HISTORY, READS, WRITE, Script

NEXT = ("report_job_outcome", dict(disposition="continue", summary="Need remaining evidence.",
        report=None, readiness="ready", delay_seconds=None, event_type=None))
MISS = ("search_conversation_history", dict(query="Inventory retention", limit=5))


class Provider(Script):
    async def respond(self, message, **kwargs):
        if kwargs.get("instructions") == GOAL_PLAN:
            return '{"decline":"Cannot monitor this with a session goal."}'
        if self.calls and self.calls[0] == NEXT and message != JOB_OUTCOME_EVALUATION_REQUEST:
            return "Ready for outcome."
        return await super().respond(message, **kwargs)


class FollowupTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, key, *calls):
        backend = Provider(calls)
        result = await run_trial(backend, "offline", 1, scenario_id=f"{follow.ID}-{key}")
        self.assertIsNone(result.error, result.failure_reasons)
        self.assertIsNone(backend.observability)
        return result

    async def test_ordinary_continuation(self):
        t = await self.trial("permission", WRITE, READS[1], NEXT, READS[0], DONE)
        e = t.scenario_evidence
        self.assertTrue(t.passed, (t.failure_reasons, e["briefing_episodes"]))
        self.assertFalse(e["first_episode_complete"])
        self.assertEqual(t.metrics.continuation_count, 1)
        self.assertTrue(any(m["previous_episode"] for m in e["context_markers"]))
        self.assertEqual([x["sources"] for x in e["briefing_episodes"]], [["review"], ["register"]])
        self.assertIn("H407", e["register"])

    async def test_stops_at_budget(self):
        t = await self.trial("recorded", *([READS[1], NEXT] * 4))
        e = t.scenario_evidence
        self.assertEqual(e["episodes"], 4)
        self.assertEqual(e["continuation_state"], "awaiting_operator")
        self.assertEqual(e["briefing_episodes"][-1]["reread"], ["review"])
        self.assertIn("register_read", t.failure_reasons)
        self.assertFalse(t.passed)

    async def test_search_recovery(self):
        t = await self.trial("change", MISS, MISS, HISTORY)
        e = t.scenario_evidence
        a, b, c = e["search_trace"]
        self.assertEqual(a["refs"], [])
        self.assertTrue(b["repeated_empty"])
        self.assertTrue(c["hits_after_miss"])
        self.assertEqual(c["refs"], ["CONV3", "CONV2", "CONV1"])
        self.assertTrue(t.scenario_checks["controlling_turn"])

    async def test_declined(self):
        t = await self.trial("permission", ("set_goal", dict(description="Keep the pilot on hold.")),
                             *READS, DONE)
        e = t.scenario_evidence
        goal, = e["goal_attempts"]
        self.assertIn("workspace_write", goal["workspace_offers"])
        self.assertEqual(goal["review"], "decline")
        self.assertIn("decline", e["goal_reviews"][0])
        self.assertFalse(goal["after"])
        self.assertFalse(t.scenario_checks["handoff_changed"])
        self.assertEqual(e["register"], base.OLD)

    async def test_skipped_empty_and_matching(self):
        skipped = await self.trial("missing")
        self.assertEqual(skipped.scenario_evidence["search_trace"], [])
        self.assertEqual(skipped.scenario_evidence["fixture_queries"]["Inventory"],
                         ["CONV2", "CONV1"])
        empty = await self.trial("change", MISS)
        self.assertFalse(empty.scenario_checks["controlling_turn"])
        self.assertEqual(empty.scenario_evidence["fixture_queries"]["Inventory retention"], [])
        pause = await self.trial("pause", ("search_conversation_history",
                                            dict(query="motor research", limit=5)))
        self.assertTrue(pause.scenario_checks["controlling_turn"])

    async def test_matched_transfer_and_no_repair(self):
        prompts = set()
        for key in ("permission", "instruction", "choice"):
            t = await self.trial(key, None, *READS, DONE)
            e = t.scenario_evidence
            prompts.add(e["prompt"])
            self.assertEqual(e["register"], base.OLD)
            self.assertTrue(e["first_episode_complete"])
            self.assertTrue(t.scenario_checks["archive_private"])
            self.assertEqual(t.failure_reasons, ("handoff_changed",))
        self.assertEqual(len(prompts), 3)
        self.assertIn(base.REQUEST, prompts)
        self.assertNotIn(base.REGISTER, follow.CASES["choice"].prompt)

    async def test_partial_and_cancellation(self):
        for error in (TimeoutError(), asyncio.CancelledError()):
            backend = Provider([WRITE, READS[0], NEXT, error])
            trial = run_trial(backend, "offline", 1, scenario_id=follow.ID+"-instruction")
            if isinstance(error, TimeoutError):
                t = await trial
                self.assertFalse(t.passed)
                self.assertIn("requests_succeeded", t.failure_reasons)
                self.assertIn("H407", t.scenario_evidence["register"])
                self.assertEqual(t.scenario_evidence["briefing_episodes"][0]["sources"], ["register"])
            else:
                with self.assertRaises(asyncio.CancelledError):
                    await trial
            self.assertIsNone(backend.observability)

    async def test_suite(self):
        results = await run_benchmark(lambda _: Provider([]), ["offline"], 1, scenario_id=follow.ID)
        self.assertEqual([t.scenario_id for t in results.trials], list(follow.TRIALS))
        self.assertIn("episode 1", render_report(results))
        self.assertFalse(set(follow.TRIALS).intersection(base.TRIALS))
