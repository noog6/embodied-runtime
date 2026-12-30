import unittest
from unittest.mock import patch
from embodied_runtime import lab_console as lab


@patch.dict("os.environ", LAB_INVENTORY="lab.v1")
class LabTests(unittest.IsolatedAsyncioTestCase):
    def test_scope(self):
        self.assertEqual(lab.route("ask How many spare robotics components do we currently have available?"), "lab available")
        for command in ("ask receive 3 boards", "ask how many spare motors?", "inventory receive 1"):
            self.assertIsNone(lab.route(command))
        with patch.dict("os.environ", LAB_INVENTORY=""):
            self.assertIsNone(lab.route("ask how many spares?"))

    async def test_guard(self):
        with patch.object(lab, "exchange", side_effect=OSError) as send:
            self.assertIn("disabled", await lab.execute("other", "lab list", "a"*32))
            send.assert_not_called()
            cmd = 'lab receive 1 "Servo" "Bin"'
            self.assertIn("lab receipt " + "a"*32, await lab.execute("cog", cmd, "a"*32))
            send.assert_called_once_with(cmd, "a"*32)
            self.assertIn("No current", await lab.execute("cog", "lab available", "b"*32))
