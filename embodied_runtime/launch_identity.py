"""Allow-listed startup evidence. No filesystem or Git access during cognition."""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import subprocess


def _revision(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value):
        return value
    return None


def checkout_head() -> str | None:
    """Report the imported checkout's HEAD, never an unrelated working directory."""
    try:
        root = Path(__file__).resolve().parents[1]
        if not (root / ".git").exists():
            return None
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel", "HEAD"],
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True, timeout=2, check=True, text=True,
        )
        directory, sha = result.stdout.splitlines()
        return _revision(sha) if Path(directory) == root else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


@dataclass(frozen=True, slots=True)
class LaunchIdentity:
    checkout_head_at_launch: str | None = None
    deployment_version: int | None = None
    package_revision_at_deploy: str | None = None
    runtime_revision_at_deploy: str | None = None
    charter_sha256: str | None = None
    operating_principles_sha256: str | None = None

    @classmethod
    def capture(cls, manifest, documents):
        version = manifest.get("version")
        return cls(
            checkout_head_at_launch=checkout_head(),
            deployment_version=version if type(version) is int and 0 < version < 2**63 else None,
            package_revision_at_deploy=_revision(manifest.get("package_revision")),
            runtime_revision_at_deploy=_revision(manifest.get("runtime_revision")),
            charter_sha256=documents.get("Charter"),
            operating_principles_sha256=documents.get("Operating principles"),
        )

    def describe(self):
        return dict(asdict(self),
                    basis="Launch metadata. Document digests identify loaded bytes. "
                          "HEAD does not verify a clean tree. Null means no evidence.")
