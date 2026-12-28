"""Offline maintenance preview v1. A packet is data, never an execution grant."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from uuid import UUID


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require(ok):
    if not ok:
        raise ValueError("invalid maintenance preview")


@dataclass(frozen=True)
class Order:
    assignment: str
    job: int
    run: int
    task: str
    expires: int
    attempts: int
    micro_usd: int
    suite_sha256: str

    def validate(self, now):
        for key in (self.assignment, self.task):
            require(type(key) is str and str(UUID(key)) == key and UUID(key).version == 4)
        require(self.assignment != self.task and type(now) is int and
                all(type(v) is int and 0 < v < 2**63 for v in
                    (self.job, self.run, self.attempts, self.expires, self.micro_usd)))
        require(self.job > 9 and self.run > 48 and 0 < self.expires - now <= 900
                and self.attempts <= 3 and self.micro_usd <= 250000)
        require(type(self.suite_sha256) is str and re.fullmatch('[a-f0-9]{64}', self.suite_sha256))


@dataclass(frozen=True)
class Pins:
    candidate: str
    documentation: str
    evidence: str
    mapping: str
    source: str
    guide: str

    def validate(self):
        refs = (self.candidate, self.documentation, self.evidence)
        require(all(type(x) is str and re.fullmatch('[a-f0-9]{40}', x) for x in refs))
        require(len(set(refs)) == 3)
        require(all(type(x) is str and re.fullmatch('[a-f0-9]{64}', x)
                    for x in (self.mapping, self.source, self.guide)))


def manifest(order, pins, source, guide, now):
    order.validate(now)
    pins.validate()
    for raw, expected in ((source, pins.source), (guide, pins.guide)):
        require(type(raw) is bytes and 0 < len(raw) <= 65536 and digest(raw) == expected)
        require(b"\0" not in raw and raw.decode("utf-8").strip())
    return canonical(dict(contract="inventory-maintenance-preview-v1",
                          product="lab-inventory", profile="cog", scope="offline",
                          change="reject-sidecar-ancestors", suite="inventory-export-v3",
                          order=vars(order), pins=vars(pins),
                          sizes={"inventory.py": len(source), "PRODUCT.md": len(guide)},
                          baseline_checks=1, seconds_per_test=30, release="blocked"))
