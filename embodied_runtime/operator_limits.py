"""Process-local resource bounds. No additional tools or authority are granted."""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields


@dataclass(frozen=True, slots=True)
class OperatorLimits:
    history_chars: int = field(default=2_000, metadata={"maximum": 32_000})
    excerpt_chars: int = field(default=600, metadata={"maximum": 2_000})
    workspace_read_chars: int = field(default=16_000, metadata={"minimum": 8_000, "maximum": 32_000})
    operator_acquisitions: int = field(default=2, metadata={"maximum": 6})

    def __post_init__(self) -> None:
        for field in fields(self):
            ceiling = field.metadata["maximum"]
            minimum = field.metadata.get("minimum", field.default)
            value = getattr(self, field.name)
            if type(value) is not int or not minimum <= value <= ceiling:
                raise ValueError(f"EMBODIED_{field.name.upper()} must be {minimum}..{ceiling}")

    @classmethod
    def from_environment(cls, env: Mapping[str, str]) -> "OperatorLimits":
        values = {}
        for field in fields(cls):
            name = "EMBODIED_" + field.name.upper()
            if name in env:
                raw = env[name]
                if not (1 <= len(raw) <= 5 and raw.isascii() and raw.isdecimal()):
                    raise ValueError(f"{name} must be a decimal integer")
                values[field.name] = int(raw)
        return cls(**values)
