"""Pure offline consumer and budget model. No runtime dispatch or durable authority."""
from dataclasses import dataclass, replace

from .maintenance import Order, Pins, digest, manifest, require


@dataclass(frozen=True)
class Page:
    path: str
    offset: int
    version: str
    content: bytes
    final: bool


def _assemble(pages, path, version):
    data = bytearray()
    done = False
    for index, page in enumerate(pages):
        require(index < 64 and not done and page.path == path and page.version == version)
        require(type(page.offset) is int and page.offset == len(data) and type(page.final) is bool)
        require(type(page.content) is bytes and 0 < len(page.content) <= 16384
                and len(data) + len(page.content) <= 65536)
        data.extend(page.content)
        done = page.final
    require(done and digest(data) == version)
    return bytes(data)


def consume(raw: bytes, source_pages, guide_pages, *, expected: Order, pins: Pins, now: int):
    """Expected owner, caps and pins come from outside the untrusted packet."""
    expected.validate(now)
    pins.validate()
    require(type(raw) is bytes and 0 < len(raw) <= 4096)
    source = _assemble(source_pages, "inventory.py", pins.source)
    guide = _assemble(guide_pages, "PRODUCT.md", pins.guide)
    require(raw == manifest(expected, pins, source, guide, now))
    return source, guide


@dataclass(frozen=True)
class Budget:
    """Simulate one outstanding call per assignment. Never reset or spend a live ledger."""
    order: Order
    charged: int = 0
    tasks: tuple = ()
    outstanding: int = 0

    def reserve(self, assignment, task, maximum, now):
        self.order.validate(now)
        require(assignment == self.order.assignment and not self.outstanding)
        require(len(self.tasks) < self.order.attempts and task not in self.tasks)
        require(self.tasks or task == self.order.task)
        replace(self.order, task=task).validate(now)
        require(type(maximum) is int and 0 < maximum <= self.order.micro_usd - self.charged)
        return replace(self, tasks=self.tasks + (task,), outstanding=maximum)

    def settle(self, assignment, task, actual):
        require(assignment == self.order.assignment and self.outstanding and task == self.tasks[-1])
        require(type(actual) is int and 0 <= actual <= self.outstanding)
        return replace(self, outstanding=0, charged=self.charged + actual)


def successor(budget, *, assignment, task, source, parent, prior_failures,
              failures, cleanup, settled, now):
    """Offline eligibility only. Inputs must come from independently validated receipts."""
    budget.order.validate(now)
    require(assignment == budget.order.assignment and budget.tasks and task == budget.tasks[-1])
    require(not budget.outstanding and settled is True and cleanup is True)
    require(type(source) is bytes and 0 < len(source) <= 65536 and digest(source) == parent)
    for cases in (prior_failures, failures):
        require(type(cases) is frozenset and all(type(k) is str and k for k in cases))
    return bool(failures and failures < prior_failures and len(budget.tasks) < budget.order.attempts
                and budget.charged < budget.order.micro_usd)
