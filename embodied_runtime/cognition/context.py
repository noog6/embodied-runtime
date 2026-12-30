"""Allow-listed, immutable grounding for one cognition request."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from embodied_runtime.cognition.working_memory import (
    WorkingMemoryTurn,
    render_working_memory,
)
from embodied_runtime.cognition.cache_diagnostics import join_sections
from embodied_runtime.cognition.goals import ActiveGoal, render_active_goal
from embodied_runtime.temporal_context import TemporalContext, TemporalSituation


@dataclass(frozen=True, slots=True)
class CognitionContext:
    """Selected primitive values copied from the current application view."""

    profile_id: str
    profile_name: str
    profile_description: str
    lifecycle: str
    battery_voltage_v: float | None
    battery_observed_at: datetime | None
    platform_hostname: str | None
    platform_model: str | None
    platform_system: str | None
    platform_release: str | None
    platform_machine: str | None
    platform_python_version: str | None
    platform_uptime_seconds: float | None
    platform_load_averages: tuple[float, float, float] | None
    platform_memory_total_bytes: int | None
    platform_memory_available_bytes: int | None
    platform_cpu_temperature_celsius: float | None
    hardware_backend: str
    hardware_is_physical: bool
    hardware_capabilities: tuple[str, ...]
    body_backend: str | None
    body_is_physical: bool | None
    body_capabilities: tuple[str, ...] | None
    body_yaw_degrees: float | None
    body_pitch_degrees: float | None
    presence_status: str
    presence_source: str | None
    camera_backend: str | None
    camera_is_physical: bool | None
    camera_is_running: bool | None

    def __post_init__(self) -> None:
        if (self.battery_observed_at is not None and
                (self.battery_observed_at.tzinfo is None or
                 self.battery_observed_at.utcoffset() is None)):
            raise ValueError("battery_observed_at must be an offset-aware datetime")

    def render(self) -> str:
        """Render a stable provider-neutral instruction block."""
        lines = [
            "Runtime context",
            "The following context is supplied by the robot runtime and is authoritative",
            "at the moment this request began. Treat unknown or unavailable values",
            "literally. Do not invent missing robot or sensor state.",
            "Evidence freshness applies to every changing fact. Report current state only",
            "from matching runtime facts or successful observations valid for this decision.",
            "Check subject, scope, observation time, coverage and continuing authority.",
            "Reading an old record now does not refresh its contents. Prior replies, Jobs,",
            "memory and previous tool results are historical even within this session.",
            "If evidence is missing, stale, partial, conflicting or revoked, lead with",
            "current state unknown. Never infer zero, success or unchanged state. Omit",
            "old values on current-only questions. For requested history, identify the",
            "source and time when known and keep it separate from present state.",
            "Camera resource metadata describes availability only; cognition cannot",
            "capture, access, or see images unless image data is explicitly supplied.",
            "",
            "Robot",
            f"  id: {self.profile_id}",
            f"  name: {self.profile_name}",
            f"  description: {self.profile_description or 'unavailable'}",
            "",
            "Runtime",
            f"  lifecycle: {self.lifecycle}",
        ]
        power_start = len(lines)
        lines += [
            "",
            "Power",
            f"  battery_available: {_boolean(self.battery_voltage_v is not None)}",
            f"  battery_voltage_v: {_voltage(self.battery_voltage_v)}",
            "  battery_observed_at: " + (
                "unavailable" if self.battery_observed_at is None else
                self.battery_observed_at.isoformat(timespec="seconds")
            ),
        ]
        platform_start = len(lines)
        lines += [
            "",
            "Platform",
        ]
        if self.platform_hostname is None:
            lines.append("  state: unavailable")
        else:
            lines.extend(
                (
                    f"  hostname: {self.platform_hostname}",
                    f"  model: {_value(self.platform_model)}",
                    f"  system: {_value(self.platform_system)}",
                    f"  release: {_value(self.platform_release)}",
                    f"  machine: {_value(self.platform_machine)}",
                    f"  python: {_value(self.platform_python_version)}",
                    f"  uptime_s: {_value(self.platform_uptime_seconds)}",
                    f"  load_averages: {_loads(self.platform_load_averages)}",
                    f"  memory_total_mib: {_mib(self.platform_memory_total_bytes)}",
                    f"  memory_available_mib: {_mib(self.platform_memory_available_bytes)}",
                    f"  cpu_temp_c: {_value(self.platform_cpu_temperature_celsius)}",
                )
            )
        hardware_start = len(lines)
        lines.extend(
            (
                "",
                "Hardware",
                f"  backend: {self.hardware_backend}",
                f"  physical: {_boolean(self.hardware_is_physical)}",
                f"  capabilities: {_capabilities(self.hardware_capabilities)}",
                "",
                "Body",
            )
        )
        if self.body_backend is None:
            lines.append("  state: unavailable")
        else:
            lines.extend(
                (
                    f"  backend: {self.body_backend}",
                    f"  physical: {_boolean(self.body_is_physical)}",
                    f"  capabilities: {_capabilities(self.body_capabilities)}",
                    f"  yaw_deg: {_value(self.body_yaw_degrees)}",
                    f"  pitch_deg: {_value(self.body_pitch_degrees)}",
                )
            )
        lines.extend(
            (
                "",
                "Presence",
                f"  status: {self.presence_status}",
                f"  source: {_value(self.presence_source, missing='unknown')}",
                "",
                "Camera",
            )
        )
        if self.camera_backend is None:
            lines.append("  state: unconfigured")
        else:
            lines.extend(
                (
                    "  state: configured",
                    f"  backend: {self.camera_backend}",
                    f"  physical: {_boolean(self.camera_is_physical)}",
                    f"  running: {_boolean(self.camera_is_running)}",
                )
            )
        return join_sections("runtime", [
            ("identity", "\n".join(lines[:power_start])),
            ("power", "\n".join(lines[power_start:platform_start])),
            ("platform", "\n".join(lines[platform_start:hardware_start])),
            ("hardware", "\n".join(lines[hardware_start:])),
        ], separator="\n")


def compose_cognition_instructions(
    context: CognitionContext,
    temporal_context: TemporalContext,
    temporal_situation: TemporalSituation,
    startup_prompt: str | None,
    working_memory: Sequence[WorkingMemoryTurn] = (),
    active_goal: ActiveGoal | None = None,
    selected_historical_context: str = "",
) -> str:
    """Keep operator instructions distinct from machine-generated grounding."""
    sections = []
    if startup_prompt is not None:
        sections.append(("startup", f"Operator instructions\n---------------------\n{startup_prompt}"))
    sections.extend((
        ("runtime", context.render()),
        ("clock", temporal_context.render()),
        ("timing", temporal_situation.render()),
        ("goal", render_active_goal(active_goal)),
    ))
    if selected_historical_context:
        sections.append(("history", selected_historical_context))
    sections.append(("memory", render_working_memory(working_memory)))
    return join_sections("context", sections)


def _value(value: object | None, *, missing: str = "unavailable") -> str:
    return missing if value is None else str(value)


def _boolean(value: bool | None) -> str:
    return "unknown" if value is None else str(value).lower()


def _capabilities(values: tuple[str, ...] | None) -> str:
    return "unavailable" if values is None else ", ".join(values) or "none"


def _loads(values: tuple[float, float, float] | None) -> str:
    if values is None:
        return "unavailable"
    return ", ".join(str(value) for value in values)


def _mib(value: int | None) -> str:
    return "unavailable" if value is None else f"{value / (1024 * 1024):.1f}"


def _voltage(value: float | None) -> str:
    return "unavailable" if value is None else f"{value:.3f}"
