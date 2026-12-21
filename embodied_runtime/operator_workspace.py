"""Bounded operator dialogue helpers. No storage access or authority here."""

from dataclasses import dataclass
import json
import re
import unicodedata

from embodied_runtime.cognition import CognitionToolCall, CognitionToolDefinition
from embodied_runtime.jobs.workspace import WorkspaceValidationError, validate_artifact_path


def read_many_tool(episode_limit: int) -> CognitionToolDefinition:
    return CognitionToolDefinition(
        name="workspace_read_many",
        description=(
            "Read first pages across one or more Jobs in order. Give each file its "
            "own exact Job and relative path. Never use '..' to switch Jobs. "
            "At most acquisitions_remaining files per request. One acquisition per new file. Check each status and truncation. "
            "These are separate snapshots of non-authoritative authored material."
        ),
        parameters={
            "type": "object",
            "properties": {
                "files": {"type": "array", "minItems": 2, "maxItems": episode_limit,
                          "items": {
                              "type": "object",
                              "properties": {
                                  "job": {"type": "string", "minLength": 1, "maxLength": 200},
                                  "path": {"type": "string", "minLength": 1, "maxLength": 240},
                              },
                              "required": ["job", "path"],
                              "additionalProperties": False,
                          }},
            },
            "required": ["files"],
            "additionalProperties": False,
        },
    )


def path_diagnostic(path: str) -> dict:
    """No untrusted strings in diagnostics, including invalid host paths."""
    return {
        "path_chars": len(path),
        "path_issue": "parent_component" if ".." in path.split("/") else "invalid_path",
        "hint": "Use a relative path inside the selected Job without '..'.",
    }


def expand_reads(arguments: str, remaining: int) -> list[CognitionToolCall] | dict:
    """Return a complete read plan or one bounded rejection before any I/O."""
    def reject(reason: str, **details) -> dict:
        return {
            "status": "rejected", "reason": reason, "reads_started": 0,
            "hint": f"Supply files with 2 to {remaining} distinct job/path pairs.",
            **details,
        }

    try:
        data = json.loads(arguments)
    except (ValueError, RecursionError):
        return reject("invalid_tool_arguments")
    if not isinstance(data, dict):
        return reject("invalid_tool_arguments")
    if set(data) == {"files"}:
        files = data["files"]
    elif set(data) == {"job", "paths"} and isinstance(data["paths"], list):
        # Retain the previous single-Job wire format for existing callers.
        if not 2 <= len(data["paths"]) <= remaining:
            return reject("invalid_batch_size")
        files = [{"job": data["job"], "path": p} for p in data["paths"]]
    else:
        return reject("invalid_tool_arguments")
    if not isinstance(files, list) or not 2 <= len(files) <= remaining:
        return reject("invalid_batch_size")

    reads = []
    seen = set()
    for index, item in enumerate(files, 1):
        if not isinstance(item, dict) or set(item) != {"job", "path"}:
            return reject("invalid_file_entry", item=index)
        job, path = item["job"], item["path"]
        if not isinstance(job, str) or not 1 <= len(job) <= 200:
            return reject("invalid_job_selector", item=index)
        job = job.strip()
        numeric = re.fullmatch(r"JOB[1-9][0-9]*", job)
        if (not job or any(unicodedata.category(c) in ("Cc", "Cs") for c in job)
                or (job.startswith(("JOB", "RUN")) and not numeric)
                or (numeric and int(job[3:]) > 2**63 - 1)):
            return reject("invalid_job_selector", item=index, hint="Use an exact JOB ID or Job name.")
        target = {"item": index, "requested_job": job if numeric else "by_name"}
        if not isinstance(path, str):
            return reject("invalid_file_entry", **target)
        try:
            validate_artifact_path(path)
        except WorkspaceValidationError:
            diagnostic = path_diagnostic(path)
            diagnostic["hint"] += " Set each file's job separately."
            return reject("invalid_logical_path", **target, **diagnostic)
        if (job, path) in seen:
            return reject("duplicate_file", **target)
        seen.add((job, path))
        reads.append(CognitionToolCall("workspace_read", json.dumps(
            {"job": job, "path": path, "offset_chars": 0})))
    return reads


def read_key(arguments: str) -> str:
    """Treat absent, null and integer zero offsets alike, never false or 0.0."""
    try:
        data = json.loads(arguments)
    except (ValueError, RecursionError):
        return arguments
    if not isinstance(data, dict):
        return arguments
    if data.get("offset_chars") is None:
        data["offset_chars"] = 0
    if isinstance(data.get("job"), str):
        data["job"] = data["job"].strip()
    return json.dumps(data, sort_keys=True)


_LIMIT = re.compile(
    r"\b(?:maximum of|no more than|at most|up to)\s+"
    r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s+(?:unicode\s+)?characters?\b"
    r"|\bmax_chars=([0-9]+)\b", re.IGNORECASE,
)


def character_limit(message: str, ceiling: int) -> int:
    """Conservative ceiling on submitted text, independent of model arguments."""
    for match in _LIMIT.finditer(message):
        digits = (match[1] or match[2]).replace(",", "").lstrip("0") or "0"
        if len(digits) <= len(str(ceiling)):
            ceiling = min(ceiling, int(digits))
    return ceiling


@dataclass(frozen=True)
class Correction:
    job_id: int
    path: str
    mode: str
    submitted_chars: int

    def instruction(self, limit: int) -> str:
        target = json.dumps({"job": f"JOB{self.job_id}", "path": self.path, "mode": self.mode})
        return (
            f"Draft rejected before publication ({self.submitted_chars} characters, "
            f"maximum {limit}). No change occurred. One correction available only for "
            f"{target}. Rewrite concisely well under the limit with a complete ending "
            "or explain why you cannot. No other tools or retries."
        )
