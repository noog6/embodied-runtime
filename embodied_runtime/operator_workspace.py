"""Bounded operator dialogue helpers. No storage access or authority here."""

from dataclasses import dataclass
import json
import re

from embodied_runtime.cognition import CognitionToolCall, CognitionToolDefinition


def read_many_tool(remaining: int) -> CognitionToolDefinition:
    return CognitionToolDefinition(
        name="workspace_read_many",
        description=(
            "Prefer for multiple named files in one Job. Read their first pages in "
            "order, one acquisition per new path. Check each status and truncation. "
            "These are separate snapshots of non-authoritative authored material."
        ),
        parameters={
            "type": "object",
            "properties": {
                "job": {"type": "string", "minLength": 1, "maxLength": 200},
                "paths": {"type": "array", "minItems": 2, "maxItems": remaining,
                          "items": {"type": "string", "minLength": 1, "maxLength": 240}},
            },
            "required": ["job", "paths"],
            "additionalProperties": False,
        },
    )


def expand_reads(arguments: str, remaining: int) -> list[CognitionToolCall]:
    """Validate the entire envelope before allowing any I/O."""
    try:
        data = json.loads(arguments)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, dict) or set(data) != {"job", "paths"}:
        return []
    job, paths = data["job"], data["paths"]
    if (not isinstance(job, str) or not 1 <= len(job) <= 200
            or not isinstance(paths, list) or not 2 <= len(paths) <= remaining
            or any(not isinstance(p, str) or not 1 <= len(p) <= 240 for p in paths)
            or len(set(paths)) != len(paths)):
        return []
    return [CognitionToolCall("workspace_read", json.dumps(
        {"job": job, "path": path, "offset_chars": 0})) for path in paths]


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
