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
    source = wire.trusted(folder / "inventory.py", 65536)
    guide = wire.trusted(folder / "PRODUCT.md", 65536)
    preview = manifest(order, Pins(**m["pins"]), source, guide, int(time.time()))
    require(wire.trusted(folder / "manifest.json", 4096) == preview)
    assessment = commission_evidence.review_pair(
        wire.trusted(folder / "pair.json", 8192), expected_digest=m["request"],
        batch=m["batch"], bundle=m["bundle"], control_source=m["control"],
        candidate_source=m["baseline"])
    require(len(assessment.failures) == 15)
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
    result = commission_evidence._review(observation, grant["source"])
    require(not result.gaps and result.verdict in ("pass", "fail"))
    expected = dict(**observation, grant=grant, submission=submission, verdict=result.verdict)
    require(raw == canonical(expected) + b"\n")
    return dict(receipt=expected, defects=[dict(case=k, severity="S2", priority="P1")
                                          for k in result.failures])


def report(view):
    record = view["receipt"]
    failures = record["summary"]["failed"]
    summary = f"Private inventory draft {record['verdict']}. Release blocked."
    evidence = (f"{summary} Source {record['grant']['source']}. Request {record['request']}. "
                f"Original checks passed. Expanded cases passed {15-len(failures)}/15. "
                f"Outstanding S2/P1 scenarios: {', '.join(failures) or 'none'}. "
                f"Synthetic tests only, {record['wall_s']} s, cleanup verified.")
    return True, summary, evidence
