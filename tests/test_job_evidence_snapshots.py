"""Historical Job evidence is a small projection of successful runtime reads."""
import json
import unittest

from embodied_runtime.cognition import InitiativeAcquisitionOutcome
from embodied_runtime.jobs.continuity import MAX_SNAPSHOT_CHARS, historical_snapshots


def acquisition(tool="shared_inspect_job_run", **changes):
    result = dict(status="ok", retrieved_at="2026-12-24T16:53:00+00:00",
                  job={"id": 4, "name": "private name"},
                  job_run={"id": 27, "status": "completed"},
                  summary="private summary", report="private report")
    result.update(changes)
    return InitiativeAcquisitionOutcome(tool, "ok", json.dumps(result))


class SnapshotTests(unittest.TestCase):
    def test_allowlist_and_provenance(self):
        recent = acquisition("inspect_recent_job_results", coverage={"has_more": True},
                             results=[{"run_id": "RUN27", "summary": "private"}])
        text = historical_snapshots((acquisition(), recent, acquisition("workspace_read")))
        self.assertNotIn("private", text)
        exact, history = json.loads(text)
        self.assertEqual(exact, dict(tool="shared_inspect_job_run", job="JOB4", run="RUN27",
                                    status="completed", retrieved_at="2026-12-24T16:53:00+00:00"))
        self.assertEqual(history["recent_completed"], ["RUN27"])
        self.assertEqual(history["job"], "JOB4")
        self.assertTrue(history["more"])

    def test_failed_or_malformed_reads_carry_no_facts(self):
        tool = "shared_inspect_job_run"
        invalid = (
            InitiativeAcquisitionOutcome(tool, "rejected", acquisition().runtime_result),
            InitiativeAcquisitionOutcome(tool, "ok", "invalid"),
            acquisition(status="unavailable"), acquisition(retrieved_at="2026-12-24"),
            acquisition(job={"id": True}), acquisition(job_run={"id": 1, "status": "invented"}),
            acquisition("inspect_job_catalog", jobs=[{"job": "JOB1"}]),
            acquisition("inspect_recent_job_results", results=[{"run_id": "RUN1 extra"}]),
        )
        self.assertEqual(historical_snapshots(invalid), "")
        self.assertEqual(historical_snapshots((acquisition(), *invalid)),
                         historical_snapshots((acquisition(),)))

    def test_latest_whole_snapshots_fit_even_at_catalog_limit(self):
        def page(start):
            return acquisition("inspect_job_catalog", next_after_job_id=start + 11,
                               jobs=[dict(job=f"JOB{i}", enabled=True, description="private",
                                          latest_run=dict(run=f"RUN{i}", status="interrupted"))
                                     for i in range(start, start + 12)])

        text = historical_snapshots((page(100000), page(200000), acquisition()))
        self.assertLessEqual(len(text), MAX_SNAPSHOT_CHARS)
        self.assertNotIn("private", text)
        catalog, exact = json.loads(text)
        self.assertTrue(catalog["more"])
        self.assertEqual(len(catalog["catalog_rows"]), 12)
        self.assertEqual(catalog["catalog_rows"][0]["job"], "JOB200000")
        self.assertEqual(exact["run"], "RUN27")
        self.assertEqual(len(json.loads(historical_snapshots([acquisition()] * 4))), 3)
