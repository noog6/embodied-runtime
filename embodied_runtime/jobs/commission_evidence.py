"""Offline review of operator-pinned worker commissioning records. No Job authority."""
import json
import math
import re

from .maintenance import canonical, digest, require
from .maintenance_evidence import _matrix


def _pin(value):
    require(type(value) is str and re.fullmatch("[a-f0-9]{64}", value))


def _review(record, source, *, maintenance=False):
    require(set(record) == {"request", "id", "wall_s", "cleanup", "evidence", "summary"})
    _pin(record["request"])
    _pin(record["id"])
    elapsed = record["wall_s"]
    require(record["cleanup"] is True and type(elapsed) in (int, float)
            and 0 < elapsed <= 30 and math.isfinite(elapsed))
    evidence = record["evidence"]
    require(set(evidence) == {"prior", "extension"})
    names = ("normal", "same", "relative", "symlink", "hardlink", "journal",
             "wal", "shm", "write_failure")
    expected = dict(source=source, suite="inventory-export-v2", self_test=0,
                    lifecycle=True, export_checks="pass", failures={},
                    cases={k: [0 if k == "normal" else 2, True, 0] for k in names})
    if maintenance:
        from .inventory_feedback import _code, _export
        prior = evidence["prior"]
        failures, cases = prior["failures"], prior["cases"]
        require(type(cases) is dict and set(cases) == set(names)
                and type(failures) is dict and set(failures) <= set(names)
                and all(failures.values()) and _code(prior["self_test"])
                and type(prior["lifecycle"]) is bool)
        for name in names:
            _export(name, cases[name], failures.get(name, []))
        expected.update(cases=cases, failures=failures, self_test=prior["self_test"],
                        lifecycle=prior["lifecycle"], export_checks="fail" if failures else "pass")
    require(canonical(evidence["prior"]) == canonical(expected))
    rows = evidence["extension"]
    require(type(rows) is list and len(rows) == 15)
    observations = []
    for row in rows:
        require(type(row) is list and len(row) == 3)
        suffix, shape, outcome = row
        method = "open_api" if shape in ("existing", "alias") else "cli"
        observations.append([suffix, shape, method, outcome])
    passed = expected["self_test"] == 0 and expected["lifecycle"] and not expected["failures"]
    summary, assessment = _matrix(observations, "pass" if passed else "fail")
    require(canonical(record["summary"]) == canonical(summary))
    return assessment


def review_pair(raw, *, expected_digest, batch, bundle, control_source, candidate_source):
    """Require an independently obtained digest and pins, never values from the packet."""
    require(type(raw) is bytes and 0 < len(raw) <= 8192 and digest(raw) == expected_digest)
    for value in (bundle, control_source, candidate_source):
        _pin(value)
    require(control_source != candidate_source and type(batch) is str
            and re.fullmatch("[a-z0-9]{1,20}", batch))
    try:
        data = json.loads(raw)
        control, baseline = data["control"], data["run47"]
        require(raw == canonical(dict(contract="inventory-commission-v1", batch=batch,
                                      bundle=bundle, control=control, run47=baseline)))
        require(_review(control, control_source).verdict == "pass")
        result = _review(baseline, candidate_source)
        require(result.reproduced and baseline["id"] != control["id"]
                and baseline["request"] != control["request"])
        return result
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid or inconclusive commissioning pair") from exc
