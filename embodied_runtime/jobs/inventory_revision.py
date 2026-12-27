"""Prepare a single-file JOB8 submission. No grant, transport or execution."""
from hashlib import sha256
from uuid import UUID

from .software import SOURCE, canonical

MAX_SOURCE = 64 * 1024
PATH = "inventory.py"


def snapshot(workspaces, expected: str) -> bytes:
    """Use one workspace version even when a UTF-8 code point spans multiple bytes."""
    if expected == SOURCE:
        raise ValueError("Original RUN42 bytes belong to the replay")
    data = bytearray()
    offset = 0
    for _ in range(16):
        page = workspaces.read(8, PATH, offset_chars=offset)
        if (page.path != PATH or page.content_version != expected
                or not 0 < page.size_bytes <= MAX_SOURCE or page.offset_chars != offset
                or not page.content or page.next_offset_chars != offset + len(page.content)
                or page.next_offset_chars > page.total_chars):
            raise ValueError("Incomplete or changed inventory revision")
        data.extend(page.content.encode("utf-8"))
        offset = page.next_offset_chars
        if len(data) > MAX_SOURCE:
            break
        if not page.truncated:
            if (len(data) == page.size_bytes and offset == page.total_chars
                    and sha256(data).hexdigest() == expected):
                return bytes(data)
            break
    raise ValueError("Inventory snapshot failed verification")


def prepare(app, binding, expected: str) -> bytes:
    """The future admission adapter supplies a captured binding and reviewed version."""
    def owner():
        current, _, _ = app._current_job_workspace_authority(binding, binding[2])
        job = current.job
        task = str(current.task.id)
        if (app.profile.identifier != "cog" or job.id != 8 or not job.enabled
                or str(job.target) != "agent:cog" or app.jobs.get_job(8) != job
                or current.run.job_id != 8 or current.run.id <= 45 or str(UUID(task)) != task):
            raise ValueError("Wrong revision owner")
        return dict(run=current.run.id, task=task)

    requester = owner()
    data = snapshot(app.job_workspaces, expected)
    if owner() != requester:
        raise ValueError("Stale revision owner")
    manifest = dict(contract="inventory-revision-v1", order="COG-002", profile="cog",
                    job=8, owner=requester, baseline=SOURCE, path=PATH, source=expected,
                    size=len(data), suite="inventory-export-v2")
    return canonical(manifest) + b"\n" + data
