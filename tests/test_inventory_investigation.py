import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime.benchmarks import inventory_investigation as lab
from embodied_runtime.cognition.base import TextCognitionBackend
from tests.test_inventory_decisions import DEV, DEV_REPLIES, BEST, ANSWERS, INITIAL, choices

PROVIDER = dict(backend="openai-responses", model="gpt-6-luna")
PROPOSAL = dict(decision="propose", rationale="Test fewer questions at equal coverage.",
                method="Check whether ambiguity changes the minimum available quantity.")


class Script(TextCognitionBackend):
    identifier = "script"
    observability = None

    def __init__(self, *answers, callback=None):
        self.answers = iter(answers)
        self.calls = []
        self.callback = callback

    async def respond(self, message, **options):
        assert not options["tools"] and options["tool_executor"] is None
        self.calls.append(message)
        self.observability.provider_completed("openai-responses", "gpt-6-luna", "initial",
                                              input_tokens=100, output_tokens=25)
        if self.callback:
            self.callback()
        answer = next(self.answers)
        if isinstance(answer, BaseException):
            raise answer
        return json.dumps(answer)


class InvestigationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.directory = Path(root.name) / "trial"
        self.db = self.open(True)

    def open(self, create=False):
        db = lab.Lab.open(self.directory, create=create)
        self.addCleanup(db.close)
        return db

    async def propose(self, response=PROPOSAL):
        backend = Script(DEV, DEV_REPLIES, response)
        result = await lab.review(self.db, backend, PROVIDER)
        self.assertNotIn("H10", str(backend.calls))
        self.assertEqual(len(self.db.list_runs(1)), 1)
        self.assertEqual(result["scope"]["review"]["grants"], [])
        return result

    async def approve(self):
        return self.db.approve((await self.propose())["preview_id"])

    async def test_retain_is_terminal_success(self):
        result = await self.propose(dict(decision="conclude", method=None, rationale="No gaps."))
        self.assertEqual(result["state"], "retained")
        self.assertEqual(self.db.get_run(1).status, lab.JobRunStatus.COMPLETED)
        self.assertIsNone(result["preview_id"])
        with self.assertRaises(ValueError):
            self.db.approve(None)
        with self.assertRaises(ValueError):
            await lab.execute(self.open(), Script(), PROVIDER)

    async def test_exact_approval_one_run_then_no_replay(self):
        result = await self.propose()
        backend = Script(choices("H", INITIAL), BEST, ANSWERS)
        with self.assertRaises(ValueError):
            await lab.execute(self.db, backend, PROVIDER)
        with self.assertRaises(ValueError):
            self.db.approve("stale")
        self.open().approve(result["preview_id"])
        with self.assertRaises(ValueError):
            self.db.approve(result["preview_id"])
        final = await lab.execute(self.open(), backend, PROVIDER)
        self.assertEqual(final["state"], "finished")
        self.assertEqual(len(backend.calls), 3)
        self.assertEqual(json.loads(backend.calls[1])["method"], PROPOSAL["method"])
        self.assertEqual(final["result"]["comparison"]["delta"]["resolved"], 5)
        self.assertFalse(final["result"]["comparison"]["improved"])  # more time
        self.assertEqual(self.db.get_run(2).status, lab.JobRunStatus.COMPLETED)
        with self.assertRaises(ValueError):
            await lab.execute(self.open(), backend, PROVIDER)
        self.assertEqual(len(self.db.list_runs(1)), 2)

    async def test_reject_unauthorized_method(self):
        with self.assertRaises(ValueError):
            await self.propose(dict(PROPOSAL, decision="conclude"))
        self.assertEqual(self.db.read()["state"], "interrupted")

    async def test_expired(self):
        record = await self.approve()
        with patch.object(lab.time, "time", return_value=record["scope"]["expires"]):
            with self.assertRaisesRegex(ValueError, "expired"):
                await lab.execute(self.db, Script(), PROVIDER)
        self.assertEqual(len(self.db.list_runs(1)), 1)

    async def test_revoked(self):
        await self.approve()
        self.open().revoke()
        with self.assertRaises(ValueError):
            await lab.execute(self.db, Script(), PROVIDER)

    async def test_revoke_during_dispatch(self):
        await self.approve()
        backend = Script(BEST, callback=self.open().revoke)
        with self.assertRaises(ValueError):
            await lab.execute(self.db, backend, PROVIDER)
        self.assertEqual(len(backend.calls), 1)
        self.assertEqual(self.db.read()["state"], "revoked")
        self.assertEqual(self.db.get_run(2).status, lab.JobRunStatus.INTERRUPTED)

    async def test_claim_race_and_crash(self):
        old = await self.approve()
        self.open().change(old, state="claimed")
        with self.assertRaises(ValueError):
            self.db.change(old, state="claimed")
        with self.assertRaises(ValueError):
            await lab.execute(self.open(), Script(), PROVIDER)
        self.assertEqual(len(self.db.list_runs(1)), 1)

    async def test_changed_scope(self):
        await self.approve()
        with self.assertRaises(ValueError):
            await lab.execute(self.db, Script(), dict(PROVIDER, model="other"))
        with patch.object(lab.decisions, "CHOOSE", "changed"):
            with self.assertRaises(ValueError):
                await lab.execute(self.db, Script(), PROVIDER)
        self.db.set_job_enabled(1, False)
        with self.assertRaises(ValueError):
            await lab.execute(self.db, Script(), PROVIDER)

    async def test_cancel_consumes_grant(self):
        await self.approve()
        with self.assertRaises(asyncio.CancelledError):
            await lab.execute(self.db, Script(asyncio.CancelledError()), PROVIDER)
        self.assertEqual(self.db.read()["state"], "interrupted")
        with self.assertRaises(ValueError):
            await lab.execute(self.open(), Script(), PROVIDER)

    async def test_unknown_cost_stops_review(self):
        with patch.object(lab.RunObservability, "provider_completed"):
            with self.assertRaisesRegex(ValueError, "accounting"):
                await self.propose()

    async def test_cumulative_threshold(self):
        with patch.object(lab, "LIMIT", "0.00009"):
            await self.approve()
            backend = Script(BEST, ANSWERS)
            with self.assertRaisesRegex(ValueError, "limit"):
                await lab.execute(self.db, backend, PROVIDER)
            self.assertEqual(len(backend.calls), 1)
            self.assertEqual(self.db.read()["state"], "interrupted")

    def test_existing_directory_rejected(self):
        with self.assertRaises(FileExistsError):
            self.open(True)

    async def test_cli_review_status_and_revoke(self):
        directory = self.directory.parent / "second"
        config = Path("config/mira-openai-luna.toml")
        with (patch.object(lab, "build_benchmark_backend",
                           return_value=Script(DEV, DEV_REPLIES, PROPOSAL)) as build,
              patch("builtins.print") as output):
            await lab.main(["review", str(directory), "--config", str(config)])
            result = json.loads(output.call_args.args[0])
            await lab.main(["approve", str(directory), result["preview_id"]])
            await lab.main(["revoke", str(directory)])
            await lab.main(["status", str(directory)])
            self.assertEqual(json.loads(output.call_args.args[0])["state"], "revoked")
            self.assertEqual(build.call_count, 1)

    async def test_stale_evidence(self):
        old = await self.approve()
        scope = json.loads(json.dumps(old["scope"]))
        scope["review"]["proposal"]["method"] = "substitution"
        self.db.change(old, scope=scope, preview_id=lab.digest(scope))
        with self.assertRaises(ValueError):
            await lab.execute(self.db, Script(), PROVIDER)

    async def test_equal_outcome_has_no_gain(self):
        await self.approve()
        result = await lab.execute(self.db, Script(BEST, ANSWERS, BEST, ANSWERS), PROVIDER)
        comparison = result["result"]["comparison"]
        self.assertEqual(comparison["guardrails"]["status"], "pass")
        self.assertFalse(comparison["improved"])
        self.assertEqual(comparison["human_effort"], "unknown")
