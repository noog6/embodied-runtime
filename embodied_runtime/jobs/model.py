"""Immutable domain records for durable responsibilities and their runs."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


MAX_JOB_NAME_CHARS = 200
MAX_JOB_DESCRIPTION_CHARS = 2000
MAX_RECENT_JOB_RESULTS = 5
MAX_RUN_SUMMARY_CHARS = 2000
MAX_RUN_REPORT_CHARS = 8_000
MAX_FINDING_TOPIC_CHARS = 120
MAX_FINDING_CLAIM_CHARS = 2_000
MAX_FINDING_QUERY_CHARS = 200
MAX_FINDING_SEARCH_LIMIT = 10
_TOKEN = re.compile(r"^[^\W\d][\w-]*$", re.UNICODE)
_LOCAL_TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d\Z")


class JobTriggerType(StrEnum):
    """Bounded runtime-owned catalog of durable activation triggers."""

    POWER_ATTENTION_REQUIRED = "power_attention_required"
    THERMAL_WARNING_RAISED = "thermal_warning_raised"
    MEMORY_PRESSURE_RAISED = "memory_pressure_raised"
    RUNTIME_READY = "runtime_ready"


@dataclass(frozen=True, slots=True)
class JobTrigger:
    job_id: int
    enabled: bool
    event_type: JobTriggerType

    def __post_init__(self) -> None:
        _positive_id(self.job_id, "job ID")
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be boolean")
        if not isinstance(self.event_type, JobTriggerType):
            raise TypeError("event_type must be a JobTriggerType")


ISO_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True, slots=True)
class JobSchedule:
    """One durable, explicitly zoned activation schedule."""

    job_id: int
    enabled: bool
    local_time: str | None
    timezone: str
    last_started_local_date: str | None = None
    cadence: str = "daily"
    minute: int | None = None
    last_started_slot: datetime | None = None

    schedule_id: int | None = None
    day: int | None = None
    expires: str | None = None
    anchor: str | None = None

    @property
    def weekday(self) -> str | None:
        if self.cadence == "weekly" and self.day is not None:
            return ISO_WEEKDAYS[self.day - 1]
        return None

    def __post_init__(self) -> None:
        _positive_id(self.job_id, "job ID")
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be boolean")
        if self.schedule_id is not None:
            _positive_id(self.schedule_id, "schedule ID")
        if self.cadence in ("weekly", "monthly", "quarterly", "interval"):
            ceiling = {"weekly": 7, "interval": 36500}.get(self.cadence, 31)
            if type(self.day) is not int or not 1 <= self.day <= ceiling:
                raise ValueError(f"day must be 1 through {ceiling}")
        elif self.cadence not in ("daily", "hourly") or self.day is not None:
            raise ValueError("invalid cadence or day")
        if (self.cadence == "interval") != (self.anchor is not None):
            raise ValueError("interval requires a start date")
        for stamp in (self.expires, self.anchor):
            if stamp is not None and date.fromisoformat(stamp).isoformat() != stamp:
                raise ValueError("use YYYY-MM-DD")
        if self.anchor and self.expires and self.anchor > self.expires:
            raise ValueError("expiry precedes start")
        if self.cadence != "hourly":
            if not isinstance(self.local_time, str) or _LOCAL_TIME.fullmatch(self.local_time) is None:
                raise ValueError("local_time must use strict 24-hour HH:MM format")
            if self.minute is not None:
                raise ValueError("daily schedules cannot specify minute")
        else:
            if self.local_time is not None:
                raise ValueError("hourly schedules cannot specify local_time")
            if self.minute is None:
                object.__setattr__(self, "minute", 0)
            if type(self.minute) is not int or not 0 <= self.minute <= 59:
                raise ValueError("hourly minute must be an integer from 0 through 59")
        if not isinstance(self.timezone, str):
            raise TypeError("timezone must be a string")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"unknown IANA timezone: {self.timezone!r}") from error
        if self.last_started_local_date is not None:
            try:
                datetime.strptime(self.last_started_local_date, "%Y-%m-%d")
            except (TypeError, ValueError) as error:
                raise ValueError("last_started_local_date must use YYYY-MM-DD") from error
        if self.last_started_slot is not None:
            object.__setattr__(self, "last_started_slot", _time(
                self.last_started_slot, "last_started_slot"))

    def due_slot(self, now: datetime) -> datetime | None:
        """Return only the latest due, unconsumed opportunity, as a UTC instant."""
        now = _time(now, "schedule clock")
        zone = ZoneInfo(self.timezone)
        local = now.astimezone(zone)
        today = local.date()
        if self.expires and today.isoformat() > self.expires:
            return None
        if self.cadence == "weekly" and today.isoweekday() != self.day:
            return None
        if self.cadence in ("monthly", "quarterly") and today.day != self.day:
            return None
        if self.cadence == "quarterly" and today.month not in (1, 4, 7, 10):
            return None
        if self.cadence == "interval":
            elapsed = (today - date.fromisoformat(self.anchor)).days
            if elapsed < 0 or elapsed % self.day:
                return None
        if self.cadence != "hourly":
            hour, minute = map(int, self.local_time.split(":"))
            slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            # Preserve daily calendar-date and DST behavior, including gap times.
            if local < slot or self.last_started_local_date == local.date().isoformat():
                return None
            return slot.astimezone(UTC)

        # Enumerate civil hours on both sides and both folds, validating by round
        # trip. A rollback can put an already-passed instant at a later civil
        # label than local now. Two days cover even date-line discontinuities;
        # the UTC comparison below excludes instants that are actually future.
        hour = local.replace(tzinfo=None, minute=self.minute, second=0, microsecond=0)
        candidates = []
        for offset in range(-48, 49):
            civil = hour - timedelta(hours=offset)
            for fold in (0, 1):
                slot = civil.replace(tzinfo=zone, fold=fold).astimezone(UTC)
                if slot <= now and slot.astimezone(zone).replace(tzinfo=None) == civil:
                    candidates.append(slot)
        slot = max(candidates) if candidates else None
        if slot is None or (self.last_started_slot is not None and slot <= self.last_started_slot):
            return None
        return slot


def _positive_id(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _text(value: str, label: str, limit: int, *, empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    value = value.strip()
    if not value and not empty:
        raise ValueError(f"{label} must not be empty")
    if len(value) > limit:
        raise ValueError(f"{label} must be at most {limit} characters")
    return value


def _time(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class JobTarget:
    """Open-ended assignment metadata; it does not grant execution authority."""

    kind: str
    identifier: str

    def __post_init__(self) -> None:
        for field in ("kind", "identifier"):
            value = _text(getattr(self, field), field, 100)
            if _TOKEN.fullmatch(value) is None:
                raise ValueError(f"{field} must be a simple identifier")
            object.__setattr__(self, field, value)

    def __str__(self) -> str:
        return f"{self.kind}:{self.identifier}"


@dataclass(frozen=True, slots=True)
class Job:
    """An immutable snapshot of one durable responsibility."""

    id: int
    name: str
    description: str
    enabled: bool
    target: JobTarget | None
    created_at: datetime
    updated_at: datetime
    carry_forward_enabled: bool = False
    procedure_enabled: bool = False
    procedure_experiment: bool = False

    def __post_init__(self) -> None:
        _positive_id(self.id, "job ID")
        object.__setattr__(self, "name", _text(self.name, "name", MAX_JOB_NAME_CHARS))
        object.__setattr__(self, "description", _text(
            self.description, "description", MAX_JOB_DESCRIPTION_CHARS, empty=True
        ))
        if type(self.procedure_experiment) is not bool:
            raise TypeError("procedure_experiment must be boolean")
        if type(self.procedure_enabled) is not bool:
            raise TypeError("procedure_enabled must be boolean")
        if not isinstance(self.carry_forward_enabled, bool):
            raise TypeError("carry_forward_enabled must be boolean")
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be boolean")
        if self.target is not None and not isinstance(self.target, JobTarget):
            raise TypeError("target must be a JobTarget or None")
        object.__setattr__(self, "created_at", _time(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _time(self.updated_at, "updated_at"))


class JobRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"
    INTERRUPTED = "interrupted"


TERMINAL_RUN_STATUSES = frozenset((
    JobRunStatus.COMPLETED, JobRunStatus.FAILED, JobRunStatus.STOPPED,
    JobRunStatus.INTERRUPTED,
))
RUN_TRANSITIONS = {
    JobRunStatus.PENDING: frozenset((
        JobRunStatus.RUNNING, JobRunStatus.STOPPED, JobRunStatus.INTERRUPTED,
    )),
    JobRunStatus.RUNNING: TERMINAL_RUN_STATUSES,
    JobRunStatus.COMPLETED: frozenset(),
    JobRunStatus.FAILED: frozenset(),
    JobRunStatus.STOPPED: frozenset(),
    JobRunStatus.INTERRUPTED: frozenset(),
}


class InvalidJobRunTransitionError(ValueError):
    """Raised when a durable run transition is not in the lifecycle contract."""


class FindingKind(StrEnum):
    OBSERVATION = "observation"
    SYNTHESIS = "synthesis"


class FindingEvidenceClass(StrEnum):
    RUNTIME_INSPECTION = "runtime_inspection"
    SENSOR_OBSERVATION = "sensor_observation"
    JOB_RUN_HISTORICAL = "job_run_historical"
    JOB_CATALOG_HISTORICAL = "job_catalog_historical"
    JOB_WORKSPACE_HISTORICAL = "job_workspace_historical"
    HISTORICAL_FINDING = "historical_finding"
    PERSISTENT_MEMORY = "persistent_memory"
    RUN_HISTORY = "run_history"
    OTHER_RUNTIME_ACQUISITION = "other_runtime_acquisition"


@dataclass(frozen=True, slots=True)
class FindingEvidence:
    ordinal: int
    capability: str
    status: str
    evidence_class: FindingEvidenceClass

    def __post_init__(self) -> None:
        _positive_id(self.ordinal, "evidence ordinal")
        object.__setattr__(self, "capability", _text(self.capability, "capability", 100))
        object.__setattr__(self, "status", _text(self.status, "status", 30))
        if not isinstance(self.evidence_class, FindingEvidenceClass):
            raise TypeError("evidence_class must be a FindingEvidenceClass")


@dataclass(frozen=True, slots=True)
class Finding:
    """One immutable, non-authoritative claim published by an exact JobRun."""

    id: int
    job_id: int
    run_id: int
    task_id: str
    episode_id: int
    topic: str
    kind: FindingKind
    claim: str
    evidence_basis: tuple[FindingEvidence, ...]
    published_at: datetime

    def __post_init__(self) -> None:
        _positive_id(self.id, "finding ID")
        _positive_id(self.job_id, "job ID")
        _positive_id(self.run_id, "job run ID")
        object.__setattr__(self, "task_id", _text(self.task_id, "task_id", 100))
        _positive_id(self.episode_id, "episode ID")
        topic = _text(self.topic, "topic", MAX_FINDING_TOPIC_CHARS).casefold()
        topic = re.sub(r"\s+", "_", topic)
        object.__setattr__(self, "topic", topic)
        if not isinstance(self.kind, FindingKind):
            raise TypeError("kind must be a FindingKind")
        object.__setattr__(self, "claim", _text(
            self.claim, "claim", MAX_FINDING_CLAIM_CHARS))
        if not isinstance(self.evidence_basis, tuple) or not self.evidence_basis:
            raise ValueError("evidence_basis must not be empty")
        if any(not isinstance(item, FindingEvidence) for item in self.evidence_basis):
            raise TypeError("evidence_basis must contain FindingEvidence records")
        if tuple(item.ordinal for item in self.evidence_basis) != tuple(
                sorted({item.ordinal for item in self.evidence_basis})):
            raise ValueError("evidence ordinals must be unique and ordered")
        object.__setattr__(self, "published_at", _time(self.published_at, "published_at"))


@dataclass(frozen=True, slots=True)
class JobRun:
    """An immutable snapshot of one occurrence of a Job."""

    id: int
    job_id: int
    status: JobRunStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    outcome_summary: str | None = None
    error_summary: str | None = None
    result_report: str | None = None

    def __post_init__(self) -> None:
        _positive_id(self.id, "job run ID")
        _positive_id(self.job_id, "job ID")
        if not isinstance(self.status, JobRunStatus):
            raise TypeError("status must be a JobRunStatus")
        object.__setattr__(self, "created_at", _time(self.created_at, "created_at"))
        for field in ("started_at", "finished_at"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, _time(value, field))
        for field in ("outcome_summary", "error_summary"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, _text(value, field, MAX_RUN_SUMMARY_CHARS))
        if self.result_report is not None:
            object.__setattr__(self, "result_report", _text(
                self.result_report, "result_report", MAX_RUN_REPORT_CHARS
            ))
        if self.status in TERMINAL_RUN_STATUSES and self.finished_at is None:
            raise ValueError("terminal job runs require finished_at")
        if self.status not in TERMINAL_RUN_STATUSES and self.finished_at is not None:
            raise ValueError("non-terminal job runs cannot have finished_at")
        if self.status not in TERMINAL_RUN_STATUSES and self.result_report is not None:
            raise ValueError("non-terminal job runs cannot have a result report")
        if self.status is JobRunStatus.PENDING and self.started_at is not None:
            raise ValueError("pending job runs cannot have started_at")
