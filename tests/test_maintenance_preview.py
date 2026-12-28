import os
from embodied_runtime.jobs.maintenance import Order, Pins, digest, manifest
from embodied_runtime.jobs.maintenance_preview import Budget, Page, consume, successor
from dataclasses import replace
import unittest


SOURCE = b"X"*16383 + "µ".encode()
GUIDE = b"# guide"
ORDER = Order("00000000-0000-4000-8000-000000000001", 10, 49,
              "00000000-0000-4000-8000-000000000002", 1900000100, 2, 100000, "e"*64)
PINS = Pins("a"*40, "b"*40, "c"*40, "d"*64, digest(SOURCE), digest(GUIDE))
NOW = 1900000000


class Contract(unittest.TestCase):
    def test_vector(self):
        packet = manifest(ORDER, PINS, SOURCE, GUIDE, NOW)
        self.assertEqual(digest(packet), "b23a71f131a00a586e89ecece75b20146c431072143bfd0aa08111b41338f071")

    def test_limits(self):
        for changes in (dict(job=8), dict(attempts=True), dict(attempts=4),
                        dict(micro_usd=250001), dict(expires=NOW), dict(expires=NOW+901),
                        dict(task=ORDER.assignment), dict(suite_sha256="unbound")):
            with self.assertRaises(ValueError):
                manifest(replace(ORDER, **changes), PINS, SOURCE, GUIDE, NOW)


class Preview(unittest.TestCase):
    def setUp(self):
        self.raw = manifest(ORDER, PINS, SOURCE, GUIDE, NOW)
        self.first = Page("inventory.py", 0, PINS.source, SOURCE[:16384], False)
        self.last = Page("inventory.py", 16384, PINS.source, SOURCE[16384:], True)
        self.guide = Page("PRODUCT.md", 0, PINS.guide, GUIDE, True)

    def read(self, **kwargs):
        params = dict(raw=self.raw, source_pages=[self.first, self.last], guide_pages=[self.guide],
                      expected=ORDER, pins=PINS, now=NOW)
        return consume(**(params | kwargs))

    def test_split_utf8(self):
        self.assertEqual(self.read(), (SOURCE, GUIDE))

    def test_mismatch(self):
        for case in (dict(raw=self.raw+b" "), dict(expected=replace(ORDER, job=11)),
                     dict(pins=replace(PINS, candidate="f"*40)), dict(now=ORDER.expires),
                     dict(source_pages=[self.first]), dict(source_pages=[self.last]),
                     dict(source_pages=[self.first, replace(self.last, version="e"*64)]),
                     dict(source_pages=[self.first, self.last, self.last]),
                     dict(guide_pages=[replace(self.guide, content=b"fake")])):
            with self.assertRaises(ValueError):
                self.read(**case)

    @unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "requires paired checkout")
    def test_paired(self):
        from factories.software import maintenance as other
        raw = other.manifest(other.Order(**vars(ORDER)), other.Pins(**vars(PINS)), SOURCE, GUIDE, NOW)
        self.assertEqual(self.read(raw=raw), (SOURCE, GUIDE))

    def test_accounting_preview(self):
        a, t = ORDER.assignment, ORDER.task
        next_task = t[:-1]+"3"
        held = Budget(ORDER).reserve(a, t, 80000, NOW)
        with self.assertRaises(ValueError):
            held.reserve(a, next_task, 1, NOW)
        with self.assertRaises(ValueError):
            held.settle(next_task, t, 1)
        settled = held.settle(a, t, 50000)
        for task, cost in ((t, 1), (next_task, 50001)):
            with self.assertRaises(ValueError):
                settled.reserve(a, task, cost, NOW)
        final = settled.reserve(a, next_task, 50000, NOW).settle(a, next_task, 25000)
        self.assertEqual(final.charged, 75000)
        with self.assertRaises(ValueError):
            final.reserve(a, t[:-1]+"4", 1, NOW)

    def test_successor(self):
        a, task = ORDER.assignment, ORDER.task
        spent = Budget(ORDER).reserve(a, task, 50000, NOW).settle(a, task, 1000)
        data = dict(assignment=a, task=task, source=SOURCE, parent=digest(SOURCE),
                    prior_failures=frozenset(("wal", "journal")), failures=frozenset(("wal",)),
                    cleanup=True, settled=True, now=NOW)
        self.assertTrue(successor(spent, **data))
        for cases in ((), ("wal", "journal"), ("shm",)):
            self.assertFalse(successor(spent, **(data | dict(failures=frozenset(cases)))))
        for change in (dict(assignment=task), dict(parent="f"*64), dict(cleanup=False),
                       dict(settled=False), dict(now=ORDER.expires)):
            with self.assertRaises(ValueError):
                successor(spent, **(data | change))


class Baseline(unittest.TestCase):
    def setUp(self):
        from embodied_runtime.jobs.maintenance import canonical
        from embodied_runtime.jobs.maintenance_evidence import review
        self.read = lambda raw: review(raw, order=ORDER, pins=PINS, source=SOURCE, guide=GUIDE, now=NOW)
        self.encode = canonical
        rows = [[s, k, "open_api" if k in ("existing", "alias") else "cli", "pass"]
                for s in ("journal", "wal", "shm")
                for k in ("missing", "existing", "relative", "alias", "parent_alias")]
        self.packet = dict(contract="inventory-baseline-preview-v1", source=digest(SOURCE),
                           preview=digest(manifest(ORDER, PINS, SOURCE, GUIDE, NOW)),
                           observations=rows, summary=dict(suite="inventory-export-v3",
                           prior="pass", failed=[], inconclusive=[], verdict="pass"))

    def test_reject_mismatch(self):
        from copy import deepcopy
        self.assertFalse(self.read(self.encode(self.packet)).reproduced)
        for change in (lambda p: p.update(source="a"*64), lambda p: p.update(preview="b"*64),
                       lambda p: p["observations"].pop(),
                       lambda p: p["observations"][1].__setitem__(2, "cli"),
                       lambda p: p["observations"][1].__setitem__(3, "fail"),
                       lambda p: p["observations"].reverse(),
                       lambda p: p["summary"].update(verdict="fail")):
            packet = deepcopy(self.packet)
            change(packet)
            with self.assertRaises(ValueError):
                self.read(self.encode(packet))

    def test_gap_blocks_reproduction(self):
        p = self.packet
        p["observations"][0][-1] = "fail"
        p["summary"].update(failed=["journal-missing"], verdict="fail")
        self.assertTrue(self.read(self.encode(p)).reproduced)
        p["observations"][1][-1] = "inconclusive"
        p["summary"].update(inconclusive=["journal-existing"])
        self.assertFalse(self.read(self.encode(p)).reproduced)

    @unittest.skipUnless(os.getenv("RF_ADMISSION_PAIR") == "1", "requires paired checkout")
    def test_paired_evidence(self):
        from factories.software.ancestor_checks import CASES, suite_digest
        from factories.software.maintenance_evidence import baseline
        from embodied_runtime.jobs.maintenance_evidence import review
        order = replace(ORDER, suite_sha256=suite_digest())
        results = dict.fromkeys(CASES, "pass")
        results["wal", "alias"] = "fail"
        for prior in ("pass", "fail", "inconclusive"):
            raw = baseline(order, PINS, SOURCE, GUIDE, NOW, v2=prior, results=results)
            result = review(raw, order=order, pins=PINS, source=SOURCE, guide=GUIDE, now=NOW)
            self.assertEqual(result.reproduced, prior == "pass")
            self.assertEqual(result.failures, ("wal-alias",))
