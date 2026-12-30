import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from embodied_runtime import lab_console, lab_dialogue, lab_tools as lab
from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.attachments import ImageAttachment
from embodied_runtime.conversation_media import ConversationMediaStore, MediaRetentionConfiguration
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.interaction import CONSOLE_DIALOGUE, InteractionChannel
from embodied_runtime.profile import RobotProfile
from embodied_runtime.sms import SmsInboundMessage
from tests.test_workspace_cognition import Platform, ScriptedBackend
from tests.test_workspace_images import raster

SMS = replace(CONSOLE_DIALOGUE, channel=InteractionChannel.REMOTE_TEXT)
PHOTO = "Add the item in the recent picture to our inventory. We only have 1 of them"
ITEM = "Model Z cell 7.4 V, 8 Wh, and 35C"


class Backend(ScriptedBackend):
    supports_image_input = True

    async def respond(self, message, *, image_attachments=(), **kwargs):
        self.images = image_attachments
        if self.calls and not kwargs.get("tools"):
            self.calls.pop(0)
            return self.final
        return await super().respond(message, **kwargs)


@patch.dict(os.environ, LAB_INVENTORY="lab.v1", LAB_CONVERSATION="both", LAB_TOOLS="v3")
class Tools(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.session = lab.Session()
        self.backend = Backend(final="unverified model answer")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = ConversationMediaStore(MediaRetentionConfiguration(
            database_path=Path(folder.name)/"images"))
        self.app = RobotApplication(RobotProfile("cog", "Cog"), VirtualHardwareBackend(),
            ApplicationOptions(initiative_enabled=False), platform_provider=Platform(),
            cognition_backend=self.backend, conversation_media_store=self.media)
        await self.app.start()
        self.addAsyncCleanup(self.app.stop)

    async def ask(self, text, tool=None, interaction=SMS, **args):
        channel = interaction.channel.value
        identity = uuid4().hex
        if interaction == SMS:
            identity = "SM"+identity
            self.assertIsNone(await lab_dialogue.sms("cog", SmsInboundMessage(identity, "operator", text)))
        if tool:
            self.backend.calls.append(("inventory_"+tool, args))
        with self.session.bind(channel, identity, text):
            return await self.app.request_cognition(text, interaction=interaction)

    async def photo(self):
        sid = "MM"+uuid4().hex
        image = ImageAttachment("image/jpeg", raster(), source="sms", source_message_id=sid,
                                attachment_index=0)
        with self.session.bind("remote_text", sid, "", (image,)):
            await self.app.request_cognition("", interaction=SMS, image_attachments=(image,))
        self.assertNotIn("inventory_receive", self.backend.requests[-1][1])
        return image.data

    async def test_photo_then_location(self):
        pixels = await self.photo()
        with patch.object(lab_console, "exchange", side_effect=[
                "Lab Inventory • production\nPending intake of 1 × "+ITEM,
                "Lab Inventory • production\nReceipt example"]) as send:
            answer = await self.ask(PHOTO, "receive", name=ITEM, quantity=1, location="")
            self.assertIn("Pending intake", answer)
            self.assertEqual(self.backend.images[0].data, pixels)
            self.assertEqual(send.call_args.args[0], f"lab draft remote_text 1 '{ITEM}'")
            draft = send.call_args.args[1]
            answer = await self.ask("Battery drawer", "receive", location="Battery drawer")
            self.assertIn("Receipt", answer)
            self.assertEqual(send.call_args.args[0], f"lab finish remote_text {draft} 'Battery drawer'")
            self.assertNotEqual(send.call_args.args[1], draft)
            self.assertIsNone(self.session.pending)
            self.assertNotIn("Receipt example", str(self.backend.results))

    async def test_console_and_reads(self):
        self.assertIsNone(lab_console.route("ask Show inventory"))
        with patch.object(lab_console, "exchange", return_value="verified") as send:
            for text, tool, args, expected in (
                ("Show my inventory", "search", dict(query="", offset=0), "lab browse 0"),
                ("How many spares?", "available", {}, "lab available"),
                ("Inventory: mark boards as tested-good", "update",
                 dict(selector="boards", field="condition", value="tested-good"),
                 "lab amend boards condition tested-good"),
                ("Inventory: add one "+ITEM, "receive", dict(name=ITEM, quantity=1, location=""),
                 f"lab draft console 1 '{ITEM}'"),
                ("Inventory: I received two boards in Bin", "receive",
                 dict(name="boards", quantity=2, location="Bin"), "lab receive 2 boards Bin"),
            ):
                self.assertEqual(await self.ask(text, tool, CONSOLE_DIALOGUE, **args), "verified", text)
                self.assertEqual(send.call_args.args[0], expected)
            self.assertNotIn("unverified model", await self.ask("How many spares?"))

    async def test_no_guessed_writes(self):
        with patch.object(lab_console, "exchange") as send:
            for text in (PHOTO, "I bought one cell", "Inventory: do not add one cell",
                         "Inventory: add two cell", "Inventory: add 1 cell and 2 boards",
                         "Inventory: add one cell in Bin"):
                await self.ask(text, "receive", quantity=1, name="cell", location="Shelf")
            await self.ask("Inventory: mark them as tested-good", "update",
                           selector="boards", field="condition", value="tested-good")
            await self.photo()
            self.session.photo = (self.session.photo[0], time.monotonic()-601)
            await self.ask(PHOTO, "receive", quantity=1, name="cell", location="")
            send.assert_not_called()

    async def test_scope(self):
        with self.session.bind("remote_text", "bad", PHOTO):
            self.assertIsNone(lab.current("cog", SMS))
        with self.session.bind("console", uuid4().hex, PHOTO):
            self.assertIsNone(lab.current("other", CONSOLE_DIALOGUE))
            self.assertIsNone(lab.current("cog", SMS))
            with patch.dict(os.environ, LAB_TOOLS=""):
                self.assertIsNone(lab.current("cog", CONSOLE_DIALOGUE))

    async def test_cancel_expiry_and_unknown_commit(self):
        pending = ("a"*32, time.monotonic(), "remote_text")
        with patch.object(lab_console, "exchange", side_effect=TimeoutError) as send:
            self.session.pending = pending
            self.assertIn("cancelled", await self.ask("cancel"))
            self.assertIsNone(self.session.pending)
            self.session.pending = (pending[0], time.monotonic()-601, "remote_text")
            await self.ask("Bin", "receive", location="Bin")
            self.session.pending = pending
            await self.ask("Bin", "receive", location="Different")
            send.assert_not_called()
            self.session.pending = pending
            self.assertIn("Commit unknown", await self.ask("Bin", "receive", location="Bin"))
            send.assert_called_once()
            self.assertIsNone(self.session.pending)

    async def test_place_in_sentence_and_retry(self):
        pending = ("a"*32, time.monotonic(), "remote_text")
        self.session.pending = pending
        with patch.object(lab_console, "exchange", return_value="Receipt") as send:
            for text, place in (("Store it in the inventory", "inventory"),
                                ("It is on my current work desk", "Shelf"),
                                ("Maybe here", "here"), ("Where?", "where")):
                self.assertIn("physically stored", await self.ask(text, "receive", location=place))
                self.assertEqual(self.session.pending, pending)
            send.assert_not_called()
            self.assertEqual(await self.ask("It is on my current work desk", "receive",
                                            location="work desk"), "Receipt")
            self.assertEqual(send.call_args.args[0], f"lab finish remote_text {pending[0]} 'work desk'")
            self.assertIsNone(self.session.pending)

    async def test_no_model_call_then_recover(self):
        pending = ("b"*32, time.monotonic(), "console")
        self.session.pending = pending
        with patch.object(lab_console, "exchange", return_value="Receipt") as send:
            self.assertIn("physically stored", await self.ask("Hmm", interaction=CONSOLE_DIALOGUE))
            self.assertEqual(self.session.pending, pending)
            text = "It is on my current work desk"
            await self.ask(text, "receive", CONSOLE_DIALOGUE, location=text)
            self.assertEqual(send.call_args.args[0], f"lab finish console {pending[0]} 'current work desk'")

    async def test_inline_photo_and_media_placeholder(self):
        await self.photo()
        text = PHOTO.replace("to our", "into our")+" and it is on my workdesk"
        with patch.object(lab_console, "exchange", return_value="Receipt") as send:
            for name in ("attachment 1", "Image #2", "MEDIA"+"b"*32, "photo", "item 1"):
                self.assertIn("product name", await self.ask(text, "receive", quantity=1,
                                                            name=name, location="workdesk"))
                self.assertIsNone(self.session.pending)
            for prompt, location in ((PHOTO, "workdesk"), (text, "Bin"), (PHOTO, "inventory")):
                await self.ask(prompt, "receive", name=ITEM, quantity=1, location=location)
            send.assert_not_called()
            self.assertEqual(await self.ask(text, "receive", name=ITEM, quantity=1,
                                            location="Work desk"), "Receipt")
            self.assertEqual(send.call_args.args[0], f"lab receive 1 '{ITEM}' workdesk")
            self.assertIsNone(self.session.pending)
