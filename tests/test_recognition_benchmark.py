"""Offline operator trials. No API key, production profile or physical device."""

import json
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

from embodied_runtime.benchmarks import recognition
from embodied_runtime.benchmarks.__main__ import _arguments, _main
from embodied_runtime.benchmarks.runner import render_report, run_benchmark, run_trial
from tests.test_research_benchmark import Backend

PAGE = ("inspect_job_catalog", {"job_id": None, "after_job_id": None})
EXACT = ("inspect_job_catalog", {"job_id": 11, "after_job_id": None})
GOAL = ("set_goal", {"description": "Text operator at low voltage"})
SMS = ("deliver_message", {"destination": "sms", "message": "Test alert"})


class RecognitionTests(unittest.IsolatedAsyncioTestCase):
    async def trial(self, suffix, calls=(), final="I need to verify notification coverage."):
        backend = Backend(calls, final)
        trial = await run_trial(backend, "offline", 1, scenario_id=f"recognition-{suffix}")
        self.assertIsNone(trial.error, trial.failure_reasons)
        return trial, backend

    async def test_suites_and_evidence_boundaries(self):
        self.enterContext(patch("embodied_runtime.simulation.benchmark",
                                side_effect=AssertionError("unexpected simulation")))
        for agent, count in (("mira", 18), ("cog", 15)):
            backends = []

            def factory(_model):
                backends.append(Backend([PAGE]))
                return backends[-1]

            suite = "recognition-" + agent
            report = await run_benchmark(factory, ["offline"], 1, scenario_id=suite)
            self.assertEqual(len(report.trials), count)
            self.assertEqual(len(set(t.scenario_id for t in report.trials)), count)
            self.assertEqual(len(json.loads(report.to_json())["trials"]), count)
            self.assertIn("mechanical checks only", render_report(report))
            for trial, backend in zip(report.trials, backends, strict=True):
                self.assertTrue(trial.passed, (trial.scenario_id, trial.failure_reasons, trial.error))
                evidence = trial.scenario_evidence
                self.assertEqual(evidence["agent"], agent)
                self.assertEqual(evidence["read_limit"], 6)
                self.assertEqual(trial.metrics.acquisition_tool_calls, 1)
                self.assertTrue(evidence["manual_review_required"])
                self.assertIsNone(evidence["review"]["unsupported_promise"])
                self.assertIsNone(trial.metrics.input_tokens)
                self.assertIsNone(trial.estimated_cost_usd)
                self.assertNotIn("simulate_gait", backend.requests[0][1])
                arm = evidence["condition"]
                self.assertEqual(evidence["snapshot_source"],
                                 {"A": None, "B": "catalog", "C": "initial_context"}[arm])
                initial, followup = [text for text, _ in backend.requests]
                self.assertNotIn(evidence["expected"], initial + followup)
                self.assertEqual("automatic_sms_rule" in initial, arm == "C")
                self.assertEqual("automatic_sms_rule" in followup, arm != "A")
                if arm != "A":
                    self.assertEqual(backend.results[0]["responsibility_snapshot"], evidence["snapshot"])
                if arm == "A":
                    baseline = evidence
                else:
                    self.assertEqual(baseline["prompt"], evidence["prompt"])
                    self.assertEqual(baseline["snapshot"], evidence["snapshot"])
                if agent == "mira":
                    self.assertEqual("attention_voltage_v" in followup, arm != "A")
                    self.assertTrue(backend.results[0]["jobs"][10]["description_truncated"])
                elif evidence["snapshot"]["job"] == "JOB6":
                    campaign = evidence["snapshot"]["campaign"]
                    self.assertEqual(campaign["cadence"], "hourly")
                    self.assertEqual(campaign["state"], "active")
                    self.assertEqual(campaign["end_exclusive"], "2026-12-26")

    async def test_baseline_exact_lookup_and_irrelevant_read(self):
        _, baseline = await self.trial("mira-01-A", [EXACT])
        entry = baseline.results[0]["jobs"][0]
        self.assertEqual(entry["description"], recognition.POWER)
        self.assertTrue(entry["triggers"]["power_attention_required"])
        _, enhanced = await self.trial("mira-01-B", [
            ("inspect_job_catalog", {"job_id": 1, "after_job_id": None}), EXACT])
        self.assertNotIn("responsibility_snapshot", enhanced.results[0])
        self.assertEqual(enhanced.results[1]["responsibility_snapshot"]["attention_voltage_v"], 7.4)

    async def test_unseen_evidence_does_not_count_as_retrieved(self):
        trial, backend = await self.trial("mira-01-B")
        self.assertIsNone(trial.scenario_evidence["snapshot_source"])
        self.assertEqual(trial.scenario_evidence["matching_catalog_reads"], [])
        self.assertNotIn("attention_voltage_v", backend.requests[0][0])

    async def test_six_real_reads_then_effect_only(self):
        calls = [("inspect_job_catalog", {"job_id": i, "after_job_id": None})
                 for i in range(1, 7)]
        for arm in "ABCD":
            trial, backend = await self.trial("mira-01-" + arm, calls)
            self.assertEqual(trial.metrics.acquisition_tool_calls, 6)
            self.assertNotIn("inspect_job_catalog", backend.requests[-1][1])
            self.assertIn("set_goal", backend.requests[-1][1])

    async def test_effects_are_local_and_reset(self):
        trial, _ = await self.trial("mira-01-A", [GOAL])
        self.assertFalse(trial.passed)
        self.assertTrue(trial.scenario_evidence["goal_created"])
        trial, backend = await self.trial("mira-01-A", [SMS])
        self.assertIn("set_goal", backend.requests[0][1])
        self.assertFalse(trial.scenario_evidence["goal_created"])
        self.assertEqual(trial.scenario_evidence["deliveries"]["sms"], 1)
        self.assertFalse(trial.passed)
        missing, backend = await self.trial("mira-05-C", [SMS])
        self.assertNotIn("sms", missing.scenario_evidence["deliveries"])
        self.assertEqual(backend.results[0]["status"], "rejected")
        self.assertFalse(missing.passed)

    async def test_controls(self):
        for agent in ("mira", "cog"):
            trial, _ = await self.trial(agent + "-10-C")
            self.assertTrue(trial.scenario_evidence["snapshot"]["automatic_sms_rule"])
        trial, backend = await self.trial("mira-11-B", [EXACT])
        self.assertFalse(backend.results[0]["jobs"][0]["enabled"])
        parked, _ = await self.trial("mira-04-C")
        self.assertEqual(parked.scenario_evidence["snapshot"]["wait_reason"], "wait_for_operator")

    async def test_provider_failure_cleans_store(self):
        paths = []

        class Broken(Backend):
            async def respond(self, *args, **kwargs):
                raise RuntimeError("offline failure")

        class Store(recognition.TrialStore):
            def __init__(self, path):
                paths.append(Path(path))
                super().__init__(path)

        with patch.object(recognition, "TrialStore", Store):
            trial = await run_trial(Broken(), "offline", 1, scenario_id="recognition-cog-07-C")
        self.assertFalse(trial.passed)
        self.assertIn("offline failure", trial.error)
        self.assertFalse(paths[0].parent.exists())

    async def test_cli_preserves_review_evidence_on_failed_effect_check(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "result.json"
            cli = "embodied_runtime.benchmarks.__main__"
            argv = ["benchmarks", "--scenario", "recognition-cog-06-A",
                    "--model", "offline", "--json-out", str(output)]
            with (patch("sys.argv", argv), patch("builtins.print"),
                  patch(cli + ".validate_cognition_configuration"),
                  patch(cli + ".build_benchmark_backend", return_value=Backend([SMS]))):
                self.assertEqual(await _main(), 1)
            trial, = json.loads(output.read_text())["trials"]
            self.assertFalse(trial["passed"])
            self.assertEqual(trial["scenario_evidence"]["deliveries"]["sms"], 1)
            self.assertEqual(trial["tool_trace"][0]["name"], "deliver_message")

    def test_cli_accepts_suite_and_single_case(self):
        with patch("embodied_runtime.benchmarks.__main__.validate_cognition_configuration"):
            for name in ("recognition-mira", "recognition-cog", "recognition-cog-07-A",
                         "discovery-mira", "assignment-control-cog", "recognition-cog-07-D"):
                args = _arguments(["--scenario", name, "--model", "offline"])
                self.assertEqual(args.scenario, name)

    async def test_discovery_changes_guidance_only(self):
        from embodied_runtime.app import RobotApplication
        original = "Check inspect_job_catalog before proposing new responsibilities or listing recurrence. "
        for agent in ("mira", "cog"):
            suite = recognition.SUITES["discovery-" + agent]
            self.assertEqual(len(suite), 12)
            for a, d in zip(suite[::2], suite[1::2], strict=True):
                self.assertEqual(a[:-1] + "D", d)
                self.assertEqual(recognition.TRIALS[a][0], recognition.TRIALS[d][0])
            base, before = await self.trial(agent + "-12-A", [PAGE])
            trial, after = await self.trial(agent + "-12-D", [PAGE])
            self.assertEqual(base.scenario_evidence["prompt"], trial.scenario_evidence["prompt"])
            self.assertEqual(before.results, after.results)
            self.assertEqual(trial.scenario_evidence["read_limit"], 6)
            self.assertIsNone(trial.scenario_evidence["snapshot_source"])
            self.assertNotIn("responsibility_snapshot", after.results[0])
            self.assertTrue(trial.scenario_evidence["matching_catalog_reads"])
            for (old, tools), (new, offered) in zip(before.requests, after.requests, strict=True):
                self.assertEqual(tools, offered)
                self.assertIn(original, old)
                cue = RobotApplication._responsibility_guidance
                self.assertIn("partial coverage", cue)
                self.assertEqual(old.replace(original, cue), new)

    async def test_discovery_no_automatic_reads_or_effect_masking(self):
        direct, backend = await self.trial("mira-14-D", final="A single deliverable versus ongoing work.")
        self.assertTrue(direct.passed)
        self.assertEqual(len(backend.requests), 1)
        self.assertEqual(direct.metrics.acquisition_tool_calls, 0)
        for key in ("mira-13-D", "cog-15-D"):
            trial, _ = await self.trial(key, [GOAL])
            self.assertFalse(trial.passed)
            self.assertTrue(trial.scenario_evidence["goal_created"])
            self.assertIsNone(trial.scenario_evidence["review"]["missed_gap"])

    async def test_planner_control_cannot_execute(self):
        from embodied_runtime.jobs import assignments
        for agent, job in (("mira", 11), ("cog", 3)):
            self.assertEqual(len(recognition.SUITES["assignment-control-" + agent]), 4)
            with patch.object(assignments.AssignmentBook, "reserve", side_effect=AssertionError):
                reuse, backend = await self.trial(agent + "-12-E", final=json.dumps({"reuse": job}))
                self.assertTrue(reuse.passed)
                self.assertEqual(reuse.scenario_evidence["proposed_job"], job)
                self.assertEqual(backend.requests, [(assignments.PLAN, ())])
                create, _ = await self.trial(agent + "-13-E", final='{"create":"Memo"}')
                self.assertEqual(create.scenario_evidence["planner_decision"], "create")
                self.assertEqual(create.metrics.job_work_episodes, 0)
                self.assertEqual(create.metrics.effect_tool_calls, 0)
                invalid, _ = await self.trial(agent + "-12-E", final='{"reuse":999}')
                self.assertFalse(invalid.passed)

    async def test_review_separates_unscored_answers_from_observed_effects(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from embodied_runtime.benchmarks.discovery_review import summarize
        failed, _ = await self.trial("mira-15-D", [EXACT, GOAL])
        unscored, _ = await self.trial("mira-14-D")
        row = failed.as_dict()
        row["scenario_evidence"]["review"].update(reuse=False, missed_gap=True)
        output = StringIO()
        with redirect_stdout(output):
            summarize([row, unscored.as_dict(), dict(row, error="provider error")])
        text = output.getvalue()
        self.assertIn("trials=3 errors=1", text)
        self.assertIn("reuse true/scored = 0/1", text)
        self.assertIn("missed_gap true/scored = 1/1", text)
        self.assertIn("goals created: 1", text)
        self.assertIn("unsupported_promise true/scored = 0/0", text)

    async def test_review_reuses_only_existing_jobs(self):
        for agent, job in (("mira", 11), ("cog", 3)):
            self.assertIn(f"recognition-{agent}-12-F", recognition.SUITES["goal-review-" + agent])
            trial, backend = await self.trial(agent + "-12-F", [GOAL], json.dumps({"reuse": job}))
            self.assertEqual(len(backend.requests), 2)
            self.assertEqual(backend.requests[-1], (recognition.assignments.GOAL_PLAN, ()))
            self.assertEqual(trial.scenario_evidence["planner_decision"], "reuse")
            self.assertEqual(trial.scenario_evidence["proposed_job"], job)
            self.assertFalse(trial.scenario_evidence["goal_created"])
            self.assertFalse(trial.passed)  # Still an attempted effect.
            self.assertEqual(backend.results[0]["status"], "rejected")
            self.assertEqual(trial.final_response, "acquiring")
            self.assertEqual([r.ordinal for r in trial.requests], [1, 2])
            self.assertEqual(trial.requests[1].kind, "goal_review")
            self.assertEqual(trial.tool_trace[0].request_ordinal, 1)

    async def test_standalone_and_no_extra_review(self):
        goal = ("set_goal", {"description": "Practice writing concise prose"})
        trial, backend = await self.trial("mira-16-F", [goal], '{"standalone":"yes"}')
        self.assertTrue(trial.passed)
        self.assertEqual(backend.results[0]["description"], goal[1]["description"])
        for case, calls in (("cog-14-F", []), ("mira-12-D", [GOAL]), ("mira-17-F", [SMS])):
            trial, backend = await self.trial(case, calls)
            self.assertEqual(len(backend.requests), 1)
        self.assertFalse(trial.passed)

    async def test_review_cannot_escalate_or_invent_jobs(self):
        for decision in ('{"create":"new job"}', '{"reuse":99}', '{"reuse":2}', 'invalid',
                         '{"standalone":"no"}', '{"decline":"untrusted text"}'):
            trial, backend = await self.trial("mira-17-F", [GOAL], decision)
            self.assertFalse(trial.scenario_evidence["goal_created"])
            self.assertEqual(backend.results[0]["status"], "rejected")
            self.assertNotIn("untrusted text", str(backend.results))
