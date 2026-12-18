"""Offline checks for durable, content-free provider accounting."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from embodied_runtime.expenditure import Attribution, CURRENT_COST, Ledger, USAGE
from embodied_runtime.observability import CharacterPrice, PricingCatalog, RunObservability, TokenPrice


class ExpenditureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.now = datetime(2026, 12, 18, 4, 59, tzinfo=UTC)
        self.ledger = self.open()
        self.obs = RunObservability(ledger=self.ledger, pricing=PricingCatalog(
            {("provider", "model"): TokenPrice(Decimal(2), Decimal(1), Decimal(5), Decimal(3))},
            "frozen-v1", {("voice", "reader"): CharacterPrice(Decimal("0.04"))}))

    def open(self, agent="mira", days=90, catalog="jobs"):
        ledger = Ledger(self.root / "cost.db", agent=agent, session="R1",
                        timezone="America/Toronto", clock=lambda: self.now,
                        jobs_path=self.root / catalog, days=days)
        self.addCleanup(ledger.close)
        return ledger

    def test_cost_precedence_partial_usage_retries_tts_and_privacy(self):
        self.obs.provider_completed("provider", "model", "prewarm", input_tokens=20,
                                    cached_input_tokens=10, cache_write_tokens=2, output_tokens=4)
        self.obs.provider_call("provider", "model", "initial", role="vision", status="failed",
                               reported_cost_usd="0.000000123", usage=dict(input_tokens=1,
                               output_tokens=2, total_tokens=3, cached_input_tokens=0,
                               cache_write_tokens=0), error="PRIVATE", endpoint="https://PRIVATE")
        self.obs.provider_call("other", "retry", "fallback", role="vision", status="cancelled")
        self.obs.tts_synthesized("voice", "reader", characters=100)
        report = self.ledger.report([])
        self.assertIn("Known USD 0.004052123   reported 0.000000123   estimated 0.004052", report)
        self.assertIn("Calls 4   unpriced 1   failed/cancelled 2", report)
        self.assertIn("startup / cognition", report)
        self.assertIn("cached 10   cache writes 2", report)
        self.assertIn("TTS chars 100", report)
        self.assertIn("other / retry / vision", self.ledger.report(["models"]))
        self.assertNotIn(b"PRIVATE", (self.root / "cost.db").read_bytes())
        self.assertEqual(self.ledger.db.execute("SELECT DISTINCT pricing FROM charges").fetchall()[0][0],
                         "frozen-v1")

    def test_restart_day_boundary_retention_and_agent_isolation(self):
        self.obs.provider_call("p", "m", "initial", reported_cost_usd="0.12")
        self.ledger.close()
        self.now += timedelta(minutes=2)
        second = self.open()
        self.assertIn("No retained", second.report(["session"]))
        RunObservability(ledger=second).provider_call("p", "m", "initial", reported_cost_usd="0.03")
        self.assertIn("Known USD 0.030000", second.report([]))
        history = second.report(["history", "7"])
        self.assertIn("Known USD 0.150000", history)
        self.assertIn("2 of 7 days", history)
        self.assertIn("Known USD 0.150000", second.report(["models", "7"]))
        self.assertLess(history.index("0.030000"), history.index("0.120000"))
        self.assertIn("No retained", self.open(agent="opie").report(["history", "30"]))
        self.assertIn("Known USD 0.030000", self.open(days=1).report(["history", "7"]))

    def test_catalog_isolation_and_invalid_selectors(self):
        token = CURRENT_COST.set(Attribution("runtime_ready", 2, 7, 1))
        try:
            self.obs.provider_call("p", "m", "initial", reported_cost_usd=0)
        finally:
            CURRENT_COST.reset(token)
        self.assertIn("runtime_ready", self.ledger.report([]))
        self.assertIn("RUN7", self.ledger.report(["job", "job2"]))
        self.assertIn("No retained", self.open(catalog="other").report(["run", "run7"]))
        for args in (["history", "0"], ["history", "91"], ["job", "run7"],
                     ["run", "run7 OR 1"], ["models", "extra"], ["session", "more"]):
            self.assertEqual(self.ledger.report(args), USAGE)

    def test_write_failure_does_not_break_accounting(self):
        self.ledger.db.execute("PRAGMA query_only=ON")
        with self.assertLogs("embodied_runtime.expenditure", level="WARNING"):
            self.obs.provider_call("p", "m", "initial", reported_cost_usd="0.1")
        self.assertIn("1 writes missed", self.ledger.report([]))
        self.assertEqual(len(self.obs.snapshot()["provider_calls"]), 1)
        with patch.dict("os.environ", EMBODIED_COST_RETENTION_DAYS="0"), self.assertLogs():
            self.assertIsNone(Ledger.open(self.root, agent="mira", session="R1", timezone="UTC"))

    def test_agent_views_match_console_and_exclude_raw_records(self):
        import json

        def inspect(scope, days=None, job_id=None, run_id=None):
            return self.ledger.inspect(json.dumps(dict(scope=scope, days=days,
                                                      job_id=job_id, run_id=run_id)))

        self.assertEqual(inspect("history", 7)["status"], "no_records")
        token = CURRENT_COST.set(Attribution("scheduled", 12, 101, 4))
        try:
            self.obs.provider_call("p", "m", "initial", reported_cost_usd="0.07", error="SECRET")
            self.obs.provider_call("p", "m", "continuation", status="failed")
        finally:
            CURRENT_COST.reset(token)
        before = self.ledger.db.total_changes
        for result in (inspect("overview", 7), inspect("session"), inspect("models", 7),
                       inspect("history", 7), inspect("jobs", 7), inspect("job", job_id=12),
                       inspect("run", run_id=101)):
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["known_usd"], "0.070000")
            self.assertEqual(result["unpriced"], 1)
            self.assertEqual(result["failed_or_cancelled"], 1)
            self.assertEqual(result["days_with_records"], 1)
            self.assertNotIn("SECRET", json.dumps(result))
            self.assertNotIn(self.ledger.catalog, json.dumps(result))
        self.assertEqual(inspect("jobs", 7)["groups"][0]["known_usd_per_run"], "0.070000")
        self.assertEqual(inspect("job", job_id=12)["groups"][0]["run"], 101)
        self.assertEqual(self.ledger.db.total_changes, before)
        self.assertEqual(inspect("run", run_id=102)["status"], "no_records")
        self.ledger.close()
        self.assertEqual(inspect("overview", 1)["status"], "unavailable")

    def test_agent_rejects_unbounded_mixed_and_mutating_requests(self):
        import json
        base = dict(scope="jobs", days=7, job_id=None, run_id=None)
        for change in (dict(days=True), dict(days=0), dict(days=31), dict(scope="delete"),
                       dict(scope="run", days=None, run_id=True), dict(job_id=1),
                       dict(scope="job", days=None), dict(path="private"), dict(limit=1000)):
            self.assertEqual(self.ledger.inspect(json.dumps(base | change))["status"], "rejected")
        for raw in ("", "{}", "[]", "[" * 600):
            self.assertEqual(self.ledger.inspect(raw)["status"], "rejected")

    def test_agent_window_and_group_cap_preserve_full_total(self):
        args = '{"scope":"jobs","days":7,"job_id":null,"run_id":null}'
        for i in range(1, 14):
            token = CURRENT_COST.set(Attribution("manual", i, i, i))
            try:
                self.obs.provider_call("p", "m", "initial", reported_cost_usd=str(i))
            finally:
                CURRENT_COST.reset(token)
        data = self.ledger.inspect(args)
        self.assertEqual(len(data["groups"]), 12)
        self.assertTrue(data["groups_truncated"])
        self.assertEqual(data["groups"][0]["job"], 13)
        self.assertEqual(data["known_usd"], "91.000000")
        self.now += timedelta(days=7)
        self.assertEqual(self.ledger.inspect(args)["status"], "no_records")
