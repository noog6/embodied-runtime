import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from embodied_runtime import lab_console, lab_dialogue as lab
from embodied_runtime.sms import SmsInboundMessage, TwilioSmsService, TwilioSmsSettings

SID = "SM" + "a"*32
EXAMPLE = "Hey Cog, inventory: I just received four boards. They're in Drawer A."


@patch.dict(os.environ, LAB_INVENTORY="lab.v1", LAB_CONVERSATION="both")
class Dialogue(unittest.IsolatedAsyncioTestCase):
    def test_shared_grammar(self):
        for message, command in (
            ("Please add four boards to inventory in Drawer A", "lab receive 4 boards 'Drawer A'"),
            (EXAMPLE, "lab receive 4 boards 'Drawer A'"),
            ("Inventory: move A to Shelf 1", "lab amend A location 'Shelf 1'"),
            ("Inventory: mark A as tested-good", "lab amend A condition tested-good"),
            ("Inventory: assign A to Robot", "lab amend A assignment Robot"),
            ("Inventory: unassign A", "lab amend A assignment ''"),
            ("Inventory: set quantity of A to zero", "lab amend A quantity 0"),
            ("Where are boards in inventory?", "lab lookup boards"),
            ("How many spare robotics components do we currently have available?", "lab available"),
        ):
            self.assertEqual(lab_console.route("ask "+message), command)

    def test_not_a_write(self):
        for text in ("I received two letters in March", "Inventory: delete everything",
                     "Inventory: add 2 A in B and 3 C in D", "Inventory: mark them as tested-good",
                     "Inventory: set quantity of A to 4?", "Inventory: maybe receive 3 A in B",
                     "Inventory: three passed, one failed", "Inventory: add two A in B\nload"):
            self.assertIn(lab.parse(text), (None, lab.HELP))

    async def test_gates(self):
        msg = SmsInboundMessage(SID, "operator", EXAMPLE)
        with patch.object(lab_console, "exchange", return_value="sent") as send:
            self.assertIsNone(await lab.sms("other", msg))
            with patch.dict(os.environ, LAB_CONVERSATION="console"):
                self.assertIn("disabled", await lab.sms("cog", msg))
            for bad in (SmsInboundMessage("bad", "operator", EXAMPLE),
                        SmsInboundMessage(SID, "operator", EXAMPLE, media=object())):
                self.assertIn("No inventory", await lab.sms("cog", bad))
            send.assert_not_called()
            await lab.sms("cog", msg)
            await lab.sms("cog", SmsInboundMessage(SID, "operator", "Inventory: add 1 A in B"))
            self.assertEqual(send.call_args_list[0].args[1], send.call_args_list[1].args[1])

    async def test_operator_worker(self):
        settings = TwilioSmsSettings("AC", "", "+100", "+101", "", "", 0, "/")
        replies = []
        gateway = SimpleNamespace(send=lambda **kw: replies.append(kw["body"]))
        cognition = AsyncMock(return_value="ordinary reply")
        service = TwilioSmsService(settings, cognition, gateway=gateway,
                                   inventory_handler=lambda m: lab.sms("cog", m))
        service._accepting = True
        form = dict(MessageSid=SID, AccountSid="AC", From="+101", To="+100", Body=EXAMPLE, NumMedia="0")
        worker = asyncio.create_task(service._run_worker())
        try:
            with self.assertLogs("embodied_runtime.sms") as logs, patch.object(
                    lab_console, "exchange", return_value="private result") as request:
                for changes in ({"From":"+102"}, {"AccountSid":"other"}, {"To":"+103"}):
                    service._accept_validated_form(form | changes)
                self.assertTrue(service._inbox.empty())
                service._accept_validated_form(form)
                service._accept_validated_form(form)
                await asyncio.wait_for(service._inbox.join(), 2)
                request.assert_called_once()
                cognition.assert_not_awaited()
                self.assertEqual(replies, ["private result"])
                service._accept_validated_form(form | dict(MessageSid="SM"+"b"*32, Body="hello"))
                await asyncio.wait_for(service._inbox.join(), 2)
                cognition.assert_awaited_once()
            self.assertNotIn("Drawer A", str(logs.output))
            self.assertNotIn("private result", str(logs.output))
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def test_webhook_rejects_before_routing(self):
        try:
            from aiohttp import web
            from multidict import MultiDict
        except ImportError:
            self.skipTest("Optional SMS web dependency missing")
        settings = TwilioSmsSettings("AC", "", "+100", "+101", "https://example.invalid", "", 0, "/")
        gateway = SimpleNamespace(validate=lambda url, form, signature: signature == "accepted")
        service = TwilioSmsService(settings, AsyncMock(), gateway=gateway, inventory_handler=AsyncMock())
        service._accepting = True
        form = MultiDict(MessageSid=SID, AccountSid="AC", From="+101", To="+100", Body=EXAMPLE, NumMedia="0")
        req = SimpleNamespace(post=AsyncMock(return_value=form), headers={})
        self.assertEqual((await service._handle_webhook(req)).status, 403)
        req.headers["X-Twilio-Signature"] = "accepted"
        form.add("Body", "another instruction")
        self.assertEqual((await service._handle_webhook(req)).status, 400)
        self.assertTrue(service._inbox.empty())
