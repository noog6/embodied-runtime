from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from embodied_runtime.jobs import SQLiteJobStore
from embodied_runtime.simulation.budget import Allowance


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "jobs.db"
        self.db = SQLiteJobStore(self.path)
        self.addCleanup(self.db.close)
        self.now = datetime(2026, 12, 18, 4, 59, tzinfo=UTC)
        self.zone = ZoneInfo("America/Toronto")
        self.day = Allowance.load(self.now, self.zone)

    def test_restart_reservation_and_local_midnight(self):
        self.assertEqual(self.day.day, "2026-12-17")
        self.day.reserve(self.db)
        other = SQLiteJobStore(self.path)
        self.addCleanup(other.close)
        self.assertEqual(self.day.admit(other)["cpu_remaining_s"], 540)
        self.assertEqual(self.day.admit(other)["wall_remaining_s"], 510)
        tomorrow = Allowance.load(self.now + timedelta(minutes=1), self.zone)
        self.assertEqual(tomorrow.admit(other)["cpu_remaining_s"], 600)
        self.assertEqual(tomorrow.admit(other)["wall_remaining_s"], 600)

    def test_partial_reservation_and_exhaustion(self):
        day = Allowance("test", "UTC", 20, 30, None)
        limits = day.reserve(self.db)
        self.assertEqual((limits.cpu_s, limits.wall_s), (20, 30))
        with self.assertRaisesRegex(RuntimeError, "exhausted"):
            day.reserve(self.db)
        day.settle(self.db, limits, cpu_s=12.25, wall_s=25.5)
        limits = day.reserve(self.db)
        self.assertEqual((limits.cpu_s, limits.wall_s), (7, 4))
        # A running failure with no CPU measurement retains all reserved CPU.
        day.settle(self.db, limits, wall_s=0.3)
        with self.assertRaisesRegex(RuntimeError, "exhausted"):
            day.admit(self.db)

    def test_cost_and_incomplete_evidence(self):
        day = Allowance("test", "UTC", 600, 600, Decimal("1.00"))
        day.admit(self.db, begin=True)
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            day.admit(self.db)
        day.finish_episode(self.db, [("estimated", Decimal(".025")), ("reported", Decimal(".05"))])
        self.assertEqual(day.admit(self.db, begin=True)["known_usd"], "0.075000")
        day.finish_episode(self.db, [("unavailable", None)])
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            day.admit(self.db)

    def test_missing_cost_is_visible_even_without_threshold(self):
        self.day.admit(self.db, begin=True)
        self.day.finish_episode(self.db, [])
        view = self.day.admit(self.db)
        self.assertFalse(view["cost_complete"])
        self.assertIsNone(view["new_episode_blocked"])

    def test_invalid_configuration(self):
        for key, value in (("CPU_S", "-1"), ("WALL_S", "1.5"), ("USD", "NaN")):
            with patch.dict(os.environ, {"EMBODIED_SIMULATION_DAILY_" + key: value}):
                with self.assertRaises(ValueError):
                    Allowance.load(self.now, self.zone)


class ConfiguredBudgetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "research.toml"
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def launch(self, settings):
        from embodied_runtime.cli import parse_launch_arguments

        self.config.write_text('[jobs]\nenabled=true\ndatabase_path="jobs.db"\n' + settings)
        _, args, effective = parse_launch_arguments(["--config", str(self.config)])
        self.assertEqual(args.simulation_daily, effective.simulation_daily)
        return Allowance.load(datetime(2026, 12, 18, tzinfo=UTC), ZoneInfo("UTC"), args.simulation_daily)

    def test_toml_survives_relaunch_and_reuses_existing_usage(self):
        settings = "simulation_daily_usd=0.25\nsimulation_daily_cpu_s=120\nsimulation_daily_wall_s=150"
        day = self.launch(settings)
        self.assertEqual((day.usd, day.cpu_s, day.wall_s), (Decimal("0.25"), 120, 150))
        store = SQLiteJobStore(self.root / "jobs.db")
        try:
            day.admit(store, begin=True)
            day.finish_episode(store, [("estimated", Decimal("0.25"))])
        finally:
            store.close()
        reopened = SQLiteJobStore(self.root / "jobs.db")
        self.addCleanup(reopened.close)
        with self.assertRaisesRegex(RuntimeError, "threshold reached"):
            self.launch(settings).admit(reopened)
        with patch.dict(os.environ, EMBODIED_SIMULATION_DAILY_USD="0.50",
                        EMBODIED_SIMULATION_DAILY_CPU_S="60"):
            override = self.launch(settings)
            self.assertEqual(override.admit(reopened)["known_usd"], "0.250000")
            self.assertEqual((override.cpu_s, override.wall_s), (60, 150))
        self.assertEqual(self.launch(settings).usd, Decimal("0.25"))

    def test_defaults_exact_decimal_and_zero(self):
        day = self.launch("")
        self.assertEqual((day.usd, day.cpu_s, day.wall_s), (None, 600, 600))
        day = self.launch('simulation_daily_usd="0.123456789123456789"')
        self.assertEqual(day.usd, Decimal("0.123456789123456789"))
        self.assertIn("threshold", self.launch("simulation_daily_usd=0").describe({})["new_episode_blocked"])
        self.assertIn("time", self.launch("simulation_daily_wall_s=0").describe({})["new_episode_blocked"])

    def test_bad_config_and_bad_override_are_rejected(self):
        from embodied_runtime.config import ConfigurationError, load_runtime_config

        for setting in ("usd=-1", "usd=true", "usd=nan", "usd=inf", 'usd="bad"',
                        "cpu_s=86401", "wall_s=-1", "cpu_s=false", "wall_s=1.5"):
            with self.subTest(setting=setting), self.assertRaises(ConfigurationError):
                self.config.write_text("[jobs]\nsimulation_daily_" + setting)
                load_runtime_config(self.config)
        with patch.dict(os.environ, EMBODIED_SIMULATION_DAILY_USD="invalid"):
            with self.assertRaisesRegex(ValueError, "threshold"):
                self.launch("simulation_daily_usd=0.25")
