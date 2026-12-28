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
