import os
import unittest
from unittest.mock import patch

from embodied_runtime.jobs.commission_evidence import review_pair
from embodied_runtime.jobs.maintenance import canonical, digest


def fixture(source, control):
    cases = {k: [0 if k == "normal" else 2, True, 0]
             for k in "normal same relative symlink hardlink journal wal shm write_failure".split()}
    prior = dict(source=source, suite="inventory-export-v2", self_test=0, lifecycle=True,
                 cases=cases, failures={}, export_checks="pass")
    rows = [[s, k, "pass"] for s in ("journal","wal","shm")
            for k in ("missing","existing","relative","alias","parent_alias")]
    if not control:
        rows[1][2] = "fail"
    summary = dict(suite="inventory-export-v3", prior="pass", inconclusive=[],
                   failed=[] if control else ["journal-existing"],
                   verdict="pass" if control else "fail")
    return dict(request=("1" if control else "2")*64, id=("3" if control else "4")*64,
                cleanup=True, wall_s=9.1, evidence=dict(prior=prior,extension=rows),
                summary=summary)


class Commission(unittest.TestCase):
    def setUp(self):
        self.pins = dict(batch="batch1", bundle="e"*64, control_source="a"*64,
                         candidate_source="b"*64)
        self.packet = dict(contract="inventory-commission-v1", batch="batch1", bundle="e"*64,
                           control=fixture("a"*64, True), run47=fixture("b"*64, False))

    def review(self, raw):
        return review_pair(raw, expected_digest=digest(raw), **self.pins)

    def test_pair_and_digest(self):
        raw = canonical(self.packet)
        self.assertEqual(self.review(raw).failures, ("journal-existing",))
        with self.assertRaises(ValueError):
            review_pair(raw, expected_digest="0"*64, **self.pins)
        for bad in (raw+b" ", b"x"*8193, b'{"batch":"batch1",'+raw[1:]):
            with self.assertRaises(ValueError):
                self.review(bad)

    def test_recomputed_digest_still_requires_consistency(self):
        for path, value in [
                (("batch",), "another"), (("bundle",), "f"*64),
                (("run47","cleanup"), 1), (("control","wall_s"), 31),
                (("run47","id"), "3"*64), (("run47","request"), "1"*64),
                (("control","evidence","prior","lifecycle"), False),
                (("run47","evidence","prior","source"), "a"*64),
                (("run47","evidence","prior","cases","normal",0), False),
                (("run47","summary","failed"), []),
                (("run47","evidence","extension",0,1), "existing"),
                (("run47","evidence","extension",1,2), "pass")]:
            with self.subTest(path=path):
                target = self.packet
                for key in path[:-1]:
                    target = target[key]
                old = target[path[-1]]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    self.review(canonical(self.packet))
                target[path[-1]] = old

    def test_gap_even_with_failure(self):
        record = self.packet["run47"]
        record["evidence"]["extension"][0][2] = "inconclusive"
        record["summary"]["inconclusive"] = ["journal-missing"]
        with self.assertRaises(ValueError):
            self.review(canonical(self.packet))

    @unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "paired checkout required")
    def test_worker_packet(self):
        from factories.software import maintenance_worker as worker
        self.pins["bundle"] = worker.bundle()
        with patch.object(worker, "read_result", side_effect=[self.packet["control"],
                                                            self.packet["run47"]]):
            raw = worker.pair(None, self.pins["batch"])
        self.assertTrue(self.review(raw).reproduced)
