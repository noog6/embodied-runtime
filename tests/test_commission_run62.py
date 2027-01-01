from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import commission_run62 as c


class CommissionTests(unittest.TestCase):
    line = "Started JOB15 as RUN68 with Task 692dbc36-9ddd-4700-af92-00a043034567."

    def test_inspect_only(self):
        with patch.object(c.time, "time", return_value=100):
            grant = c.grant_for(self.line)
        self.assertEqual(grant["action"], "inspect")
        self.assertEqual(grant["run"], 68)
        self.assertEqual(grant["expires"], 1000)
        self.assertEqual(grant["broker"], c.BROKER)

    def test_reject_wrong_context(self):
        for line in (self.line.replace("15", "16"), self.line.replace("68", "62"),
                     self.line.replace(self.line.split()[-1], c.TASK), self.line + " extra"):
            with self.assertRaises(SystemExit):
                c.grant_for(line)

    def test_owner_required(self):
        grant = c.grant_for(self.line)
        with self.assertRaises(SystemExit):
            c.verify(grant, {"owner": grant}, {})

    def test_never_retire_other_grant(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, "CONTROL", Path(tmp)), \
                patch.object(c, "inactive"), patch.object(c, "run") as run:
            (Path(tmp) / "grant.json").write_text("{}")
            with self.assertRaises(SystemExit):
                c.retire(c.grant_for(self.line))
            run.assert_not_called()

    def test_failed_upgrade_restores_prior_package(self):
        rev = "a" * 40
        before = "b" * 40
        calls = []
        def git(*args):
            return {"branch": "main", "rev-parse": before, "diff": c.ADAPTER + "\n" + c.SCRIPT}.get(args[0], "")
        def run(*args, **kw):
            calls.append(args)
            if args[:2] == ("git", "show"):
                return Path(c.__file__).read_bytes()
        with patch.object(c, "git", git), patch.object(c, "run", run), \
                patch.object(c, "inactive"), patch.object(c.tempfile, "mkdtemp", return_value="/tmp"), \
                patch.object(c, "wheel", side_effect=["old", "new"]), \
                patch.object(c, "install") as install, patch("builtins.input", return_value="DEPLOY"), \
                patch.object(c, "check_imports", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                c.deploy(rev)
        self.assertEqual([call.args[0] for call in install.call_args_list], ["new", "old"])
        self.assertEqual(calls[-1], ("sudo", "systemctl", "start", "cog.service"))
