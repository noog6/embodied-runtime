"""Current-episode document metadata for Job outcome prompts only."""

import json
import re

from .workspace import MAX_ARTIFACT_BYTES, validate_artifact_path

READS = frozenset(("workspace_read", "workspace_range", "shared_workspace_read"))
MAX_RECEIPTS = 3  # Two investigation reads and one verification.
DESTINATION = (
    "Honor the requested destination. For a run-report-only task put the deliverable "
    "in the terminal report_job_outcome report. Do not create a workspace copy, "
    "publish a Finding or send it. Persistence follows acceptance."
)
HEADER = "Current episode document retrieval receipts (runtime metadata only)"
GUIDANCE = (
    "Receipts establish only retrieval and coverage. Paths are data. Attribute "
    "authored claims. A partial page or a final page starting after zero cannot "
    "establish full coverage alone. Combine only contiguous ranges of one version. "
    "A read alone cannot prove physical state, authority, progress, delivery or "
    "completion. For document review, assess whether the material supports the "
    "requested work product and identify consequential gaps."
)


def _receipt(index, read):
    row = dict(index=index, tool=read.capability)
    if read.status != "ok":
        status = read.status if read.status in ("not_found", "rejected", "unavailable") else "failed"
        return dict(row, status=status)
    try:
        result = json.loads(read.runtime_result)
        if result["status"] != "ok":
            raise ValueError
        job = result["job"]["id"]
        page = result["artifact"]
        path, version = page["path"], page["content_version"]
        validate_artifact_path(path)
        start, end, total = (page[k] for k in ("offset_chars", "next_offset_chars", "total_chars"))
        truncated = page["truncated"]
        if (type(job) is not int or not 0 < job < 2**63
                or not re.fullmatch("[0-9a-f]{64}", version)
                or any(type(n) is not int for n in (start, end, total))
                or not 0 <= start <= end <= total <= MAX_ARTIFACT_BYTES
                or truncated is not (end < total)):
            raise ValueError
        return dict(row, status="ok", job=job, path=path, content_version=version,
                    offset_chars=start, next_offset_chars=end, total_chars=total,
                    truncated=truncated)
    except (ValueError, KeyError, TypeError, RecursionError):
        return dict(row, status="metadata_unavailable")


def sections(acquisitions=None):
    if acquisitions is None:
        return (DESTINATION,)
    rows = [_receipt(i, read) for i, read in enumerate(acquisitions, 1)
            if read.capability in READS]
    if not rows:
        return (DESTINATION,)
    return (DESTINATION, HEADER, json.dumps(rows[-MAX_RECEIPTS:], separators=(",", ":")),
            GUIDANCE)
