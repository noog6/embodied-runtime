"""Offline successor decisions over synthetic validation exports."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.investigations import preserve
from embodied_runtime.simulation.reassess import REQUEST, main, reassess
from embodied_runtime.simulation.replay import DIRECTION, GAIN
from tests.test_objective_replay import archive


def proposal():
    return dict(decision="propose", rationale="Investigate lateral displacement.",
                request=REQUEST.copy(), objective=deepcopy(DIRECTION))


class ReassessmentTests(unittest.TestCase):
    def test_win_and_drift(self):
        bundle = archive()
        before = deepcopy(bundle)
        result = reassess(bundle)
        self.assertEqual(bundle, before)
        self.assertEqual(result["decision"], "propose")
        self.assertTrue(result["review_only"])
        self.assertEqual(result["grants"], [])
        self.assertEqual(result["evidence"]["gain"]["status"], "pass")
        self.assertEqual(result["evidence"]["follow_up"]["status"], "fail")
        draft = result["proposal"]
        self.assertEqual(draft["reference_run"], 26)
        self.assertEqual(draft["source"], bundle["source"])
        self.assertEqual(draft["validation"]["friction"], [0.7, 0.95, 1.2])
        self.assertIn("admission_refused", draft["stop_on"])
        self.assertEqual(draft["request"]["experiments"], 2)

    def test_no_proposal_outcomes(self):
        missing = archive()
        del missing["validation_attempt"]["outcome"]["evaluation"]["lateral_m"]
        refused = archive()
        refused["validation_attempt"]["outcome"] = dict(status="refused", phase="admission",
                                                       error="insufficient memory")
        loss = archive()
        loss["validation_attempt"]["outcome"]["check_scores"]["idle"][0] = 0.31
        for bundle, decision in [(archive(lateral=-0.04), "conclude"), (loss, "abandon"),
                                 (missing, "escalate"), (refused, "escalate")]:
            with self.subTest(decision=decision):
                record = reassess(bundle)
                self.assertEqual(record["decision"], decision)
                self.assertIsNone(record["proposal"])
                self.assertEqual(record["grants"], [])
                with self.assertRaises(ValueError):
                    reassess(bundle, proposal())
        self.assertEqual(reassess(refused)["evidence"]["error"], "insufficient memory")

    def test_authored_intent_is_snapshotted(self):
        request = proposal()
        request["request"]["candidates"] = 2
        request["objective"]["all"][1]["threshold"] = 0.2
        record = reassess(archive(), request)
        request["objective"]["all"].clear()
        self.assertEqual(record["proposal"]["objective"]["all"][1]["threshold"], 0.2)
        self.assertEqual(record["proposal"]["request"]["candidates"], 2)
        self.assertEqual(record["evidence"]["origin"], "authored")
        for decision in ("abandon", "conclude", "escalate"):
            record = reassess(archive(), dict(decision=decision, rationale="End this line."))
            self.assertIsNone(record["proposal"])
            self.assertEqual(record["grants"], [])

    def test_cannot_inject_authority_or_evidence(self):
        for field in ("agent", "parent", "grants", "source", "schedule", "delivery", "status",
                      "validation", "stop_on", "review_only", "evidence", "method"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                reassess(archive(), dict(proposal(), **{field: True}))
        for change in (dict(objective=GAIN), dict(rationale=" "), dict(rationale="a" * 501),
                       dict(rationale="one\ntwo"), dict(objective={"eval": "true"}),
                       dict(objective=dict(version=1, all=[dict(metric="baseline_score", unit="m",
                                                              op="gt", threshold=1)]))):
            with self.assertRaises(ValueError):
                reassess(archive(), dict(proposal(), **change))
        with self.assertRaises(ValueError):
            reassess(archive(), dict(decision="activate", rationale="Start now."))

    def test_bounds_are_positive_integers_and_no_extra_fields(self):
        for name, limit in REQUEST.items():
            for value in (False, 0, -1, limit + 1, 1.0):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    reassess(archive(), dict(proposal(), request=dict(REQUEST, **{name: value})))
        for request in ({}, dict(REQUEST, experiments=1), dict(REQUEST, renew=True)):
            with self.assertRaises(ValueError):
                reassess(archive(), dict(proposal(), request=request))

    def test_conflicting_inputs_do_not_replace_first_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = reassess(archive())
            path = preserve(root, first)
            for conflict in (reassess(archive(lateral=0.01)), reassess(archive(), proposal()),
                             dict(first, grants=["activate"]), dict(first, review_id="../bad")):
                with self.assertRaises(ValueError):
                    preserve(root, conflict)
            self.assertEqual(json.loads(path.read_text()), first)
            for change in (dict(agent="another"), dict(job=7)):
                self.assertNotEqual(preserve(root, reassess(dict(archive(), **change))), path)
            self.assertEqual(len(list(root.iterdir())), 3)

    def test_concurrent_publication_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = reassess(archive())
            with patch("embodied_runtime.investigations.os.link", side_effect=OSError):
                with self.assertRaises(OSError):
                    preserve(root, record)
            self.assertEqual(list(root.iterdir()), [])
            with ThreadPoolExecutor(4) as pool:
                paths = list(pool.map(lambda _: preserve(root, record), range(8)))
            self.assertEqual(set(paths), set(root.iterdir()))
            self.assertEqual(len(set(paths)), 1)
            self.assertEqual(json.loads(paths[0].read_text()), record)

    def test_cli_repeat_and_invalid_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, authored, reviews = root / "input", root / "review", root / "records"
            source.write_text(json.dumps(archive()))
            authored.write_text("null")
            args = ["reassess", str(source), "--review", str(authored), "--reviews", str(reviews)]
            with patch("sys.argv", args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main()
            self.assertFalse(reviews.exists())
            authored.write_text(json.dumps(proposal()))
            for _ in range(2):
                output = io.StringIO()
                with patch("sys.argv", args), redirect_stdout(output):
                    main()
                record = json.loads(output.getvalue())
                self.assertEqual(record["decision"], "propose")
            self.assertEqual(len(list(reviews.iterdir())), 1)
            self.assertEqual(json.loads(source.read_text()), archive())
