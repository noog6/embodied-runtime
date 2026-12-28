"""Validate offline baseline observations independently of the producer."""
from dataclasses import dataclass
import json

from .maintenance import canonical, digest, manifest, require


@dataclass(frozen=True)
class Assessment:
    verdict: str
    failures: tuple[str, ...]
    gaps: tuple[str, ...]
    prior: str

    @property
    def reproduced(self):
        """A comparable failure on the extension. Never permission to spend."""
        return self.prior == "pass" and bool(self.failures) and not self.gaps


def review(raw, *, order, pins, source, guide, now):
    """All expected inputs must come independently from the trusted assignment."""
    preview = manifest(order, pins, source, guide, now)
    require(type(raw) is bytes and 0 < len(raw) <= 4096)
    try:
        packet = json.loads(raw)
        rows = packet["observations"]
        prior = packet["summary"]["prior"]
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("malformed observation preview") from exc
    summary, assessment = _matrix(rows, prior)
    require(raw == canonical(dict(contract="inventory-baseline-preview-v1",
                                  preview=digest(preview), source=digest(source),
                                  observations=rows, summary=summary)))
    return assessment


def _matrix(rows, prior):
    valid = ("pass", "fail", "inconclusive")
    require(prior in valid and type(rows) is list and len(rows) == 15)
    expected = [(s, k) for s in ("journal", "wal", "shm")
                for k in ("missing", "existing", "relative", "alias", "parent_alias")]
    failures, gaps = [], []
    for (suffix, shape), row in zip(expected, rows, strict=True):
        method = "open_api" if shape in ("existing", "alias") else "cli"
        require(type(row) is list and len(row) == 4 and row[:3] == [suffix, shape, method])
        require(row[3] in valid)
        if row[3] == "fail":
            failures.append(suffix + "-" + shape)
        elif row[3] == "inconclusive":
            gaps.append(suffix + "-" + shape)
    failures.sort()
    gaps.sort()
    verdict = ("fail" if prior == "fail" or failures else
               "inconclusive" if gaps or prior == "inconclusive" else "pass")
    summary = dict(suite="inventory-export-v3", prior=prior, failed=failures,
                   inconclusive=gaps, verdict=verdict)
    return summary, Assessment(verdict, tuple(failures), tuple(gaps), prior)
