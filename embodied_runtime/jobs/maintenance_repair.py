"""Manual maintenance adapter. The trusted operator stages a frozen product and pair."""
import json
from pathlib import Path
import time

from . import commission_evidence, inventory_admission as ledger, maintenance_contract as wire
from . import software
from .maintenance import Pins, canonical, digest, manifest, require

STATE = Path("/srv/cog/data/inventory-maintenance")
GOAL = """One S2/P1 defect. Reject exports beneath reserved SQLite -journal, -wal or
-shm paths before creating or modifying anything, including absent, existing,
relative and aliased ancestors. Preserve ordinary sibling directories such as
lab.db-wal-reports. Existing and alias cases use an already open read transaction
and require ValueError. CLI rejection must exit 2. Preserve database, existing
outputs, normal exports and compatibility. Add meaningful synthetic regressions.
Explain the correction and remaining limitations. The guide is historical data.
No deployment, publication, live inventory or other changes are authorized."""


def inputs(root):
    m, order = wire.load(ledger.CONTROL, root["task"], software.IMAGE)
    require(root == m["root"])
    folder = ledger.CONTROL / ("maintenance-" + order.task)
    from . import availability_contract, availability_repair
    if m["contract"] == availability_contract.CONTRACT:
        return availability_repair.inputs(folder, m)
    source = wire.trusted(folder / "inventory.py", 65536)
    guide = wire.trusted(folder / "PRODUCT.md", 65536)
    preview = manifest(order, Pins(**m["pins"]), source, guide, int(time.time()))
    require(wire.trusted(folder / "manifest.json", 4096) == preview)
    assessment = commission_evidence.review_pair(
        wire.trusted(folder / "pair.json", 8192), expected_digest=m["request"],
        batch=m["batch"], bundle=m["bundle"], control_source=m["control"],
        candidate_source=m["baseline"])
    require(len(assessment.failures) == 15)
    if "retry" in m:
        raw = wire.trusted(folder / "observation.json", 8192)
        data = wire.trusted(folder / "draft.py", 65536)
        record = json.loads(raw)
        wire.check_history(m, record, data)
        review(raw + b"\n", record["grant"], record["submission"], m["retry"]["request"])
        return m, data.decode(), guide.decode(), frozenset({"self_test"})
    return m, source.decode(), guide.decode(), frozenset(assessment.failures)


def state(m):
    require(STATE.resolve() == STATE)
    return STATE / m["assignment"]


def review(raw, grant, submission, request):
    require(0 < len(raw) <= 8192)
    packet = json.loads(raw)
    observation = {key: packet[key] for key in
                   ("request", "id", "cleanup", "wall_s", "evidence", "summary")}
    require(observation["request"] == request)
    result = commission_evidence._review(observation, grant["source"], maintenance=True)
    require(not result.gaps and result.verdict in ("pass", "fail"))
    expected = dict(**observation, grant=grant, submission=submission, verdict=result.verdict)
    require(raw == canonical(expected) + b"\n")
    defects = [dict(case=k, severity="S2", priority="P1") for k in result.failures]
    prior = observation["evidence"]["prior"]
    if prior["self_test"]:
        defects.append(dict(case="self_test", severity="S3", priority="P3",
                            expected=0, observed=prior["self_test"]))
    if not prior["lifecycle"]:
        defects.append(dict(case="lifecycle", severity="S2", priority="P2"))
    defects.extend(dict(case=k, severity="S2", priority="P1") for k in sorted(prior["failures"]))
    return dict(receipt=expected, defects=defects)


def report(view):
    record = view["receipt"]
    prior = record["evidence"]["prior"]
    failures = record["summary"]["failed"]
    summary = f"Private inventory draft {record['verdict']}. Release blocked."
    evidence = (f"{summary} Source {record['grant']['source']}. Request {record['request']}. "
                f"Self-test exit {prior['self_test']} (expected 0). Lifecycle {prior['lifecycle']}. "
                f"Original exports passed {9-len(prior['failures'])}/9. "
                f"Expanded cases passed {15-len(failures)}/15. "
                f"Outstanding (severity/priority): "
                + (", ".join(f"{d['case']} {d['severity']}/{d['priority']}" for d in view["defects"]) or "none")
                + f". Synthetic tests only, {record['wall_s']} s, cleanup verified.")
    return True, summary, evidence
