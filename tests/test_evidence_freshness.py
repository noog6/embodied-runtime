"""No host grants, external model, physical device or inventory needed."""
import unittest
from unittest.mock import patch

from embodied_runtime import inventory_query as q
from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.interaction import CONSOLE_DIALOGUE
from embodied_runtime.profile import RobotProfile
from tests.test_inventory_query import permit, response
from tests.test_workspace_cognition import Platform, ScriptedBackend

QUESTION = "How many spare robotics components do we currently have available?"


class Freshness(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = ScriptedBackend()
        self.app = RobotApplication(RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
                                    ApplicationOptions(initiative_enabled=False),
                                    platform_provider=Platform(), cognition_backend=self.model)
        await self.app.start()
        self.p = permit()
        self.offer = self.enterContext(patch.object(q, "offer", return_value=self.p))
        self.enterContext(patch.object(q, "current", return_value=True))
        self.read = self.enterContext(patch.object(q, "query"))

    async def ask(self, text=QUESTION):
        return await self.app.request_cognition(text, interaction=CONSOLE_DIALOGUE)

    async def test_changed_absent_and_revoked(self):
        for units, ids in ((17, 1), (0, 0)):
            self.offer.return_value = self.p
            self.model.calls.append((q.TOOL.name, {}))
            self.model.final = "The synthetic inventory reports 99 spare units."
            self.read.return_value = response(self.p) | dict(units=units, distinct_ids=ids)
            fresh = await self.ask()
            self.assertIn(f"{units} spare units", fresh)
            self.assertIn(f"{ids} distinct component ID", fresh)
            self.assertNotIn("99", fresh)
            self.offer.return_value = None
            self.model.final = fresh
            self.assertEqual(await self.ask(), q.UNKNOWN)
            self.assertEqual(self.app.working_memory.snapshot()[-1].assistant_text, q.UNKNOWN)
            self.assertNotIn(q.TOOL.name, self.model.requests[-1][1])
            self.assertIn(q.FRESHNESS, self.model.requests[-1][0])
            self.assertEqual(await self.ask("What about now?"), q.UNKNOWN)
        self.assertEqual(self.read.await_count, 2)

    async def test_offer_alone_and_failures_cannot_confirm_a_count(self):
        self.model.final = "The latest synthetic inventory reports 17 spare units."
        self.assertEqual(await self.ask(), q.UNKNOWN)
        self.read.assert_not_awaited()
        for status in ("stale", "denied", "timeout", "partial", "unavailable"):
            self.model.calls.append((q.TOOL.name, {}))
            self.read.return_value = dict(status=status, coverage="unknown")
            self.assertEqual(await self.ask("How many spares?"), q.UNKNOWN)

    async def test_history_and_unrelated_questions(self):
        self.offer.return_value = None
        for text, reply in (
            ("What did we last report for inventory?", "Previously we reported 17 spare units."),
            ("Explain spare inventory rules", "Only tested spare units qualify."),
            ("How many batteries fit in this case?", "Two."),
        ):
            self.model.final = reply
            self.assertEqual(await self.ask(text), reply)
        self.read.assert_not_awaited()
        self.assertIn("evidence_scope: historical_only", self.model.requests[-1][0])

    async def test_shared_grounding_without_stock_offer(self):
        self.offer.return_value = None
        await self.ask("Is the last server review current?")
        for instructions in (self.model.requests[-1][0], self.app._cognition_instructions()):
            self.assertIn("Evidence freshness", instructions)
            self.assertIn("Reading an old record now does not refresh", instructions)

    def test_wrong_scope_or_shape(self):
        good = response(self.p)
        self.assertEqual(q.ground("How many spare motors are available?",
                                  "12 spare units", good), q.UNKNOWN)
        for change in (dict(units=True), dict(coverage="unknown"), dict(distinct_ids=13)):
            self.assertEqual(q.ground(QUESTION, "12", good | change), q.UNKNOWN)
