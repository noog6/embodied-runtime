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
