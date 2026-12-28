"""Read-only view of authenticated inventory-feedback-v1 history. No dispatch."""
import json
import re
from uuid import UUID

# Relationship, expected postcondition. Every export also requires DB
# preservation, successful verified lookup and no unexpected paths.
CASES = {
    "normal": ("separate CSV", "round-trip all fields"),
    "same": ("database path", "retain original database and binding"),
    "relative": ("relative database path", "retain original database and binding"),
    "symlink": ("symlink to database", "retain link and database"),
    "hardlink": ("hard link to database", "retain link and database"),
    **{k: (f"absent lab.db-{k}", "leave reserved path absent")
       for k in ("journal", "wal", "shm")},
    "write_failure": ("existing CSV, 64-byte file limit", "retain previous CSV and binding"),
}
PRIORITIES = ("P0", "P1", "P2", "P3")
SEVERITIES = ("S1", "S2", "S3", "S4")


def _require(condition):
    if not condition:
        raise ValueError("Unverified inventory feedback")


def _code(value):
    return type(value) is int and -64 <= value <= 255


def _export(case, values, reasons):
    _require(type(values) is list and len(values) == 3)
    exit_code, preserved, lookup = values
    _require(_code(exit_code) and type(preserved) is bool and _code(lookup))
    normal = case == "normal"
    expected = 0 if normal else 2
    required = {reason for reason, applies in (
        ("database_changed", not preserved), ("lookup_failed", lookup != 0),
        ("export_failed" if normal else "expected_rejection", exit_code != expected),
    ) if applies}
    optional = {"temporary_file_left"}
    optional.update(("csv_mismatch", "invalid_csv") if normal else
                    ("target_replaced", "destination_changed"))
    _require(type(reasons) is list and all(type(r) is str for r in reasons)
             and len(reasons) == len(set(reasons))
             and required <= set(reasons) <= required | optional
             and not {"invalid_csv", "csv_mismatch"} <= set(reasons))
    _require(preserved or lookup != 0)
    if not reasons:
        return None
    labels = list(reasons)
    if case in ("journal", "wal", "shm"):
        # An initially absent sidecar contributes to the directory delta itself.
        created = "destination_changed" in reasons
        _require(created == ("target_replaced" in reasons))
        if created:
            _require("temporary_file_left" in reasons)
            labels = sorted(required) + ["reserved_path_created"]
    severity, priority = "S2", "P1"
    if not preserved:
        severity, priority = "S1", "P0"
    elif case == "write_failure" and "destination_changed" in reasons:
        priority = "P0"
    relation, postcondition = CASES[case]
    return dict(case=case, severity=severity, priority=priority, input=relation,
                expected=f"exit {expected}, {postcondition}, unchanged DB, verified lookup, no extra paths",
                observed=dict(exit=exit_code, database_preserved=preserved,
                              lookup_check=lookup, reasons=labels))


def review(raw, *, number, task, source, submission, request, priorities=None, sort_by="priority"):
    """Caller supplies pinned IDs from trusted admission and separate owner priorities.

    Neither matching bytes nor this view authenticates the sender, grants work,
    establishes current workspace freshness or approves a release.
    """
    _require(type(raw) is bytes and 0 < len(raw) <= 4096)
    try:
        _require(sort_by in ("priority", "severity"))
        return _review(raw, number, task, source, submission, request,
                       {} if priorities is None else priorities, sort_by)
    except (KeyError, TypeError, AttributeError, RecursionError, ValueError) as exc:
        raise ValueError("Unverified inventory feedback") from exc


def _review(raw, number, task, source, submission, request, priorities, sort_by):
    _require(type(number) is int and 45 < number < 2**63 and str(UUID(task)) == task
             and all(re.fullmatch("[0-9a-f]{64}", h) for h in (source, submission, request)))
    packet = json.loads(raw)
    evidence = packet["evidence"]
    cases, failures = evidence["cases"], evidence["failures"]
    developer, lifecycle = evidence["self_test"], evidence["lifecycle"]
    wall = packet["wall_s"]
    _require(type(wall) in (int, float) and 0 <= wall <= 60
             and _code(developer) and type(lifecycle) is bool
             and type(cases) is dict and set(cases) == set(CASES)
             and type(failures) is dict and set(failures) <= set(CASES)
             and all(failures.values()))
    defects = []
    for case, values in cases.items():
        defect = _export(case, values, failures.get(case, []))
        if defect:
            defects.append(defect)
    if developer:
        defects.append(dict(case="self_test", severity="S3", priority="P2",
                            input="developer self-test", expected="exit 0", observed=developer))
    if not lifecycle:
        defects.append(dict(case="lifecycle", severity="S2", priority="P1",
                            input="add, update, reopen and lookup", expected="verified lifecycle",
                            observed=False))
    checked = dict(source=source, suite="inventory-export-v2", cases=cases,
                   failures=failures, self_test=developer, lifecycle=lifecycle,
                   export_checks="fail" if failures else "pass")
    expected = dict(contract="inventory-feedback-v1", owner=dict(run=number, task=task),
                    submission=submission, request=request, attempt="revision-" + UUID(task).hex,
                    cleanup=True, wall_s=wall, evidence=checked, verdict="fail" if defects else "pass")
    _require(raw == json.dumps(expected, sort_keys=True, separators=(",", ":"),
                               allow_nan=False).encode() + b"\n")
    _require(type(priorities) is dict and set(priorities) <= {d["case"] for d in defects}
             and all(p in PRIORITIES for p in priorities.values()))
    for defect in defects:
        case = defect["case"]
        defect["id"] = "inventory-export-v2/" + case
        defect["default_priority"] = defect["priority"]
        defect["priority"] = priorities.get(case, defect["priority"])
        defect["priority_source"] = "owner" if case in priorities else "default"
    return dict(receipt=expected, defects=sorted(defects, key=lambda d: (
        d[sort_by], d["priority"], d["severity"], d["case"])))
