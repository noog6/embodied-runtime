from contextlib import redirect_stderr
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.cli import main, parse_launch_arguments


class AgentInputs(unittest.TestCase):
    def test_external_inputs_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "sample.toml").write_text('[profile]\nid="sample"\nname="Example"')
            (root / "mission").write_text("First")
            (root / "rules").write_text("Second")
            argv = ["--profiles-directory", tmp, "--profile", "sample",
                    "--config", "agents/mira/runtime.toml", "--state-directory", tmp,
                    "--charter", str(root / "mission"), "--operating-principles",
                    str(root / "rules"), "Third"]
            _, args, launch = parse_launch_arguments(argv)
            self.assertEqual(args.startup_prompt, "Charter\nFirst\n\nOperating principles\nSecond\n\nThird")
            self.assertEqual(launch.memory_database_path, root / "memory.sqlite3")
            self.assertEqual(args.jobs_database_path, root / "jobs.sqlite3")
            self.assertEqual(args.conversation_history_database_path, root / "conversations.sqlite3")
            self.assertEqual(args.conversation_media.database_path, root / "media.sqlite3")
            with patch("embodied_runtime.cli.start_run", side_effect=KeyboardInterrupt) as start:
                with self.assertRaises(KeyboardInterrupt):
                    main(argv)
                self.assertEqual(start.call_args.args[0], root / "runs")
                self.assertEqual(start.call_args.kwargs["profile"], "sample")

    def test_config_relative_defaults_override_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            folder = Path(tmp)
            config = folder / "config.toml"
            config.write_text('[runtime]\nprofile="mira"\ncharter="purpose"\noperating_principles="rules"')
            (folder / "rules").write_text("Be clear")
            argv = ["--config", str(config)]
            with self.assertRaises(SystemExit):
                parse_launch_arguments(argv)
            alternate = folder / "alternate"
            alternate.write_text("Custom charter")
            _, args, _ = parse_launch_arguments(argv + ["--charter", str(alternate), "Extra"])
            self.assertEqual(args.startup_prompt,
                             "Charter\nCustom charter\n\nOperating principles\nBe clear\n\nExtra")
            for bad in ('" "', 'false', '3'):
                config.write_text('[runtime]\nprofile="mira"\ncharter=' + bad)
                with self.assertRaises(SystemExit):
                    parse_launch_arguments(argv)

    def test_invalid_instructions_fail_before_startup(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            path = Path(tmp) / "charter"
            for value in (None, b"  ", b"bad\x00", b"\xff", b"x" * 65537):
                if value is not None:
                    path.write_bytes(value)
                with self.assertRaises(SystemExit):
                    parse_launch_arguments(["--charter", str(path)])
