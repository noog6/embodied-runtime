from hashlib import sha256
import json
import unittest

from embodied_runtime.jobs.inventory_feedback import CASES, review


class InventoryFeedbackTests(unittest.TestCase):
    def setUp(self):
        task = "11111111-1111-4111-8111-111111111111"
        self.ids = dict(number=46, task=task, source=sha256(b"test").hexdigest(),
                        request="fcc88342eff6aedc0e3330580949145b2a350a432b529bee694c72414614967b",
                        submission="989d87938b8b658a6f03d0770add273d3c2742b5918a87cbd074167ce6267632")
        cases = {key: [0 if key == "normal" else 2, True, 0] for key in CASES}
        self.evidence = dict(source=self.ids["source"], suite="inventory-export-v2", cases=cases,
                             self_test=0, lifecycle=True, export_checks="fail",
                             failures={"write_failure": ["destination_changed"]})
        self.packet = dict(contract="inventory-feedback-v1", evidence=self.evidence,
                           owner=dict(run=46, task=task), attempt="revision-" + task.replace("-", ""),
                           request=self.ids["request"], submission=self.ids["submission"],
                           cleanup=True, wall_s=5.0, verdict="fail")

    def wire(self):
        return json.dumps(self.packet, sort_keys=True, separators=(",", ":")).encode() + b"\n"

    def test_worker_fixture(self):
        self.assertEqual(sha256(self.wire()).hexdigest(),
                         "a6af443754796c6f1b97c0e88e5409ae6ce17a36887d7fc99dd506b745480aba")
        result = review(self.wire(), **self.ids)
        self.assertEqual(result["defects"][0]["observed"]["exit"], 2)
        self.evidence.update(failures={}, export_checks="pass")
        self.packet["verdict"] = "pass"
        self.assertEqual(review(self.wire(), **self.ids)["defects"], [])

    def test_owner_priority_range(self):
        for priority in ("P1", "P2", "P3", "P4"):
            result = review(self.wire(), priorities={"write_failure": priority}, **self.ids)
            defect = result["defects"][0]
            self.assertEqual(defect["priority"], priority)
            self.assertEqual(defect["default_priority"], "P1")
            self.assertEqual(defect["severity"], "S2")
        for priority in ("P0", "P5"):
            with self.assertRaises(ValueError):
                review(self.wire(), priorities={"write_failure": priority}, **self.ids)

    def test_control_pattern_and_owner_sort(self):
        for key in ("same", "relative", "hardlink", "symlink"):
            self.evidence["cases"][key] = [0, False, 2]
            self.evidence["failures"][key] = ["database_changed", "lookup_failed",
                                              "expected_rejection", "destination_changed"]
        for key in ("journal", "wal", "shm"):
            self.evidence["cases"][key] = [0, True, 0]
            self.evidence["failures"][key] = ["temporary_file_left", "target_replaced",
                                              "expected_rejection", "destination_changed"]
        before = review(self.wire(), **self.ids)
        after = review(self.wire(), priorities={"same": "P4", "wal": "P1"}, **self.ids)
        self.assertEqual(before["receipt"], after["receipt"])
        impact = review(self.wire(), priorities={"same": "P4"}, sort_by="severity", **self.ids)
        self.assertEqual(impact["defects"][3]["case"], "same")
        self.assertEqual(len(before["defects"]), 8)
        self.assertEqual(sum(d["severity"] == "S1" for d in before["defects"]), 4)
        self.assertEqual(after["defects"][-1]["severity"], "S1")
        self.assertEqual(after["defects"][-1]["case"], "same")
        self.assertIn("reserved_path_created", after["defects"][3]["observed"]["reasons"])

    def test_no_partial_or_conflicting_evidence(self):
        for key in ("request", "source", "submission"):
            with self.assertRaises(ValueError):
                review(self.wire(), **{**self.ids, key: "0"*64})
        for priorities in ({"normal": "P2"}, {"write_failure": "urgent"}):
            with self.assertRaises(ValueError):
                review(self.wire(), priorities=priorities, **self.ids)
        for change in (dict(cleanup=1), dict(verdict="pass"), dict(priority="P1"),
                       dict(owner={}), dict(wall_s=True), dict(attempt="control-positive")):
            with self.assertRaises(ValueError):
                review(json.dumps({**self.packet, **change}, sort_keys=True,
                                  separators=(",", ":")).encode() + b"\n", **self.ids)
        for change in (dict(cases={}), dict(failures={"same": ["invented"]}),
                       dict(self_test=True), dict(failures={"same": ["database_changed"]})):
            self.packet["evidence"] = {**self.evidence, **change}
            with self.assertRaises(ValueError):
                review(self.wire(), **self.ids)
