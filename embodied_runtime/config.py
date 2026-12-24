"""Strict startup configuration loading and CLI/default resolution."""

from dataclasses import dataclass
from decimal import Decimal
import math
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from embodied_runtime.images import ImageLimits
from embodied_runtime.monetary import parse_usd
from embodied_runtime.conversation_media import MediaRetentionConfiguration


@dataclass(frozen=True)
class DailyLimits:
    """Configured defaults before any process-specific overrides."""

    cpu_s: int = 600
    wall_s: int = 600
    usd: Decimal | None = None


class ConfigurationError(ValueError):
    """Raised for an operator-facing runtime configuration error."""


@dataclass(frozen=True)
class RuntimeFileConfig:
    profile: str | None = None
    hardware: str | None = None
    camera: str | None = None
    cognition: str | None = None
    vision: str | None = None
    mode: str | None = None
    timezone: str | None = None
    ctrl_c_shutdown: str | None = None
    local_console_enabled: bool | None = None
    local_console_directory: str | None = None
    charter: str | None = None
    operating_principles: str | None = None
    daily_usd: Decimal | None = None


@dataclass(frozen=True)
class OpenAICompatibleConfig:
    """Explicit model capabilities and isolated Chat Completions connection."""

    model: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    request_timeout_seconds: float = 30.0
    tool_calling: bool = False
    image_input: bool = False
    parallel_tool_calls_mode: str = "disable"


def _validate_provider_connection(*, model, base_url, api_key_env, request_timeout_seconds,
                                  prefix: str, complete: bool = True) -> None:
    for name, value in (("model", model), ("base_url", base_url), ("api_key_env", api_key_env)):
        if value is None and not complete:
            continue
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ConfigurationError(f"{prefix}.{name} must be a non-empty string")
    if base_url is not None:
        try:
            url = urlsplit(base_url)
            valid = (url.scheme in {"https", "http"} and bool(url.hostname)
                     and url.port != 0 and url.username is None and url.password is None
                     and not url.query and not url.fragment
                     and not any(char.isspace() or ord(char) < 32 for char in base_url))
        except ValueError:
            valid = False
        if not valid:
            raise ConfigurationError(
                f"{prefix}.base_url must be an HTTP(S) URL "
                "without credentials, query, or fragment"
            )
    if api_key_env is not None and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", api_key_env):
        raise ConfigurationError(f"{prefix}.api_key_env must be an environment-variable name")
    timeout = request_timeout_seconds
    if (type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0):
        raise ConfigurationError(f"{prefix}.request_timeout_seconds must be finite and positive")


def validate_compatible_config(config: OpenAICompatibleConfig, *, complete: bool = True) -> None:
    _validate_provider_connection(model=config.model, base_url=config.base_url, api_key_env=config.api_key_env,
        request_timeout_seconds=config.request_timeout_seconds, prefix="cognition.openai_compatible", complete=complete)
    if type(config.tool_calling) is not bool or type(config.image_input) is not bool:
        raise ConfigurationError("cognition.openai_compatible capabilities must be boolean")
    if config.parallel_tool_calls_mode not in ("disable", "omit"):
        raise ConfigurationError("cognition.openai_compatible.parallel_tool_calls_mode must be 'disable' or 'omit'")
    if complete and not config.tool_calling:
        raise ConfigurationError("openai-compatible requires an explicitly tool-capable model (tool_calling = true)")


@dataclass(frozen=True)
class CognitionFileConfig:
    model: str | None = None
    openai_compatible: OpenAICompatibleConfig = OpenAICompatibleConfig()


MAX_VISION_BACKENDS = 3


@dataclass(frozen=True)
class VisionBackendConfig:
    backend: str
    model: str
    api_key_env: str
    base_url: str | None = None
    request_timeout_seconds: float = 15.0


@dataclass(frozen=True)
class VisionConfiguration:
    request_timeout_seconds: float = 30.0
    backends: tuple[VisionBackendConfig, ...] = ()
    image_limits: ImageLimits = ImageLimits()


def validate_vision_backend_config(config: VisionBackendConfig) -> None:
    if config.backend not in ("openai-compatible", "openai-responses"):
        raise ConfigurationError("vision.backends.backend must be 'openai-compatible' or 'openai-responses'")
    _validate_provider_connection(model=config.model,
        base_url=config.base_url if config.backend == "openai-compatible" else "https://api.openai.com/v1",
        api_key_env=config.api_key_env, request_timeout_seconds=config.request_timeout_seconds, prefix="vision.backends")
    if config.backend == "openai-responses" and config.base_url is not None:
        raise ConfigurationError("vision.backends.base_url is only supported for openai-compatible")
    if any(char.isspace() or ord(char) < 32 for char in config.model):
        raise ConfigurationError("vision.backends.model must not contain whitespace or control characters")


def validate_vision_configuration(config: VisionConfiguration) -> None:
    if not isinstance(config.image_limits, ImageLimits):
        raise ConfigurationError("vision image_limits must be ImageLimits")
    timeout = config.request_timeout_seconds
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ConfigurationError("vision.request_timeout_seconds must be finite and positive")
    if len(config.backends) > MAX_VISION_BACKENDS:
        raise ConfigurationError(f"vision.backends accepts at most {MAX_VISION_BACKENDS} entries")
    for backend in config.backends:
        validate_vision_backend_config(backend)


@dataclass(frozen=True)
class InitiativeFileConfig:
    enabled: bool | None = None
    platform_attention: bool | None = None
    actions: bool | None = None
    messages: bool | None = None
    continuation: bool | None = None
    goal_closure: bool | None = None


@dataclass(frozen=True)
class VoiceFileConfig:
    enabled: bool | None = None
    wake_word_enabled: bool | None = None
    wake_words: list[str] | None = None
    tts: str | None = None
    fallback_tts: str | None = None
    piper_model: str | None = None
    openai_tts_model: str | None = None
    openai_tts_voice: str | None = None
    elevenlabs_tts_model: str | None = None
    elevenlabs_tts_voice_id: str | None = None
    elevenlabs_tts_speed: float | None = None
    initial_timeout_seconds: float | None = None
    followup_timeout_seconds: float | None = None


@dataclass(frozen=True)
class EarconsFileConfig:
    enabled: bool = True


@dataclass(frozen=True)
class MemoryFileConfig:
    enabled: bool = False
    database_path: Path | None = None


@dataclass(frozen=True)
class ConversationHistoryFileConfig:
    enabled: bool = False
    database_path: Path | None = None


@dataclass(frozen=True)
class JobsFileConfig:
    enabled: bool = False
    database_path: Path | None = None
    auto_continue: bool = False
    heartbeat_seconds: float = 30.0
    max_auto_steps: int = 3
    max_concurrent_work: int = 1
    scheduler_poll_seconds: float = 30.0
    shared_reads_enabled: bool = False
    findings_context_selection_enabled: bool = False
    simulation_daily: DailyLimits = DailyLimits()
    review_operator_goals: bool = False


@dataclass(frozen=True)
class InteractionFileConfig:
    environment: str | None = None


@dataclass(frozen=True)
class SmsFileConfig:
    enabled: bool = False
    backend: str = "twilio"
    bind_host: str = "127.0.0.1"
    bind_port: int = 8080
    webhook_path: str = "/sms"


@dataclass(frozen=True)
class PowerFileConfig:
    interval_seconds: float = 30.0
    attention_voltage_v: float = 7.4
    recovery_voltage_v: float = 7.7


@dataclass(frozen=True)
class RuntimeFileConfiguration:
    runtime: RuntimeFileConfig = RuntimeFileConfig()
    cognition: CognitionFileConfig = CognitionFileConfig()
    initiative: InitiativeFileConfig = InitiativeFileConfig()
    voice: VoiceFileConfig = VoiceFileConfig()
    earcons: EarconsFileConfig = EarconsFileConfig()
    memory: MemoryFileConfig = MemoryFileConfig()
    conversation_history: ConversationHistoryFileConfig = ConversationHistoryFileConfig()
    jobs: JobsFileConfig = JobsFileConfig()
    interaction: InteractionFileConfig = InteractionFileConfig()
    sms: SmsFileConfig = SmsFileConfig()
    power: PowerFileConfig = PowerFileConfig()
    vision: VisionConfiguration = VisionConfiguration()
    conversation_media: MediaRetentionConfiguration = MediaRetentionConfiguration()


@dataclass(frozen=True)
class LaunchConfiguration:
    """The small set of runtime-significant values configurable at launch."""

    profile: str
    hardware: str
    camera: str
    cognition: str
    cognition_model: str | None
    vision: str
    mode: str
    timezone: str
    interaction_environment: str
    initiative: bool
    initiative_platform_attention: bool
    initiative_actions: bool
    initiative_messages: bool
    initiative_continuation: bool
    initiative_goal_closure: bool
    voice_enabled: bool
    voice_wake_word_enabled: bool
    voice_wake_words: list[str]
    voice_tts: str
    voice_fallback_tts: str
    voice_piper_model: str | None
    voice_openai_tts_model: str
    voice_openai_tts_voice: str
    voice_elevenlabs_tts_model: str
    voice_elevenlabs_tts_voice_id: str | None
    voice_elevenlabs_tts_speed: float
    voice_initial_timeout_seconds: float
    voice_followup_timeout_seconds: float
    earcons_enabled: bool
    memory_enabled: bool
    memory_database_path: Path | None
    conversation_history_enabled: bool
    conversation_history_database_path: Path | None
    jobs_enabled: bool
    jobs_database_path: Path | None
    jobs_auto_continue: bool
    review_operator_goals: bool
    jobs_heartbeat_seconds: float
    jobs_max_auto_steps: int
    jobs_max_concurrent_work: int
    jobs_scheduler_poll_seconds: float
    shared_reads_enabled: bool
    findings_context_selection_enabled: bool
    sms_enabled: bool
    sms_backend: str
    sms_bind_host: str
    sms_bind_port: int
    sms_webhook_path: str
    power_interval_seconds: float
    power_attention_voltage_v: float
    power_recovery_voltage_v: float
    cognition_openai_compatible: OpenAICompatibleConfig = OpenAICompatibleConfig()
    vision_configuration: VisionConfiguration = VisionConfiguration()
    conversation_media: MediaRetentionConfiguration = MediaRetentionConfiguration()
    ctrl_c_shutdown: str = "auto"
    local_console_enabled: bool = True
    local_console_directory: Path | None = None
    simulation_daily: DailyLimits = DailyLimits()
    daily_usd: Decimal | None = None

    @property
    def ctrl_c_shutdown_enabled(self) -> bool:
        return self.ctrl_c_shutdown == "enabled" or (
            self.ctrl_c_shutdown == "auto" and self.mode != "console"
        )


DEFAULT_COGNITION_MODEL = "gpt-5.6-luna"


HISTORICAL_DEFAULTS = LaunchConfiguration(
    profile="mira", hardware="virtual", camera="none", cognition="none", vision="none", mode="run",
    cognition_model=DEFAULT_COGNITION_MODEL,
    timezone="UTC", interaction_environment="workstation",
    initiative=False, initiative_platform_attention=False,
    initiative_actions=False, initiative_messages=False,
    initiative_continuation=False, initiative_goal_closure=False,
    voice_enabled=False, voice_wake_word_enabled=False, voice_wake_words=["mira"],
    voice_tts="espeak", voice_fallback_tts="none", voice_piper_model=None,
    voice_openai_tts_model="gpt-4o-mini-tts", voice_openai_tts_voice="cedar",
    voice_elevenlabs_tts_model="eleven_flash_v2_5",
    voice_elevenlabs_tts_voice_id=None,
    voice_elevenlabs_tts_speed=1.0,
    voice_initial_timeout_seconds=18.0,
    voice_followup_timeout_seconds=10.0,
    earcons_enabled=True,
    memory_enabled=False, memory_database_path=None,
    conversation_history_enabled=False, conversation_history_database_path=None,
    jobs_enabled=False, jobs_database_path=None, jobs_auto_continue=False, review_operator_goals=False,
    jobs_heartbeat_seconds=30.0, jobs_max_auto_steps=3, jobs_max_concurrent_work=1,
    jobs_scheduler_poll_seconds=30.0,
    shared_reads_enabled=False,
    findings_context_selection_enabled=False,
    sms_enabled=False, sms_backend="twilio", sms_bind_host="127.0.0.1",
    sms_bind_port=8080, sms_webhook_path="/sms",
    power_interval_seconds=30.0, power_attention_voltage_v=7.4,
    power_recovery_voltage_v=7.7,
)

_RUNTIME_KEYS = {
    "daily_usd",
    "charter", "operating_principles",
    "profile", "hardware", "camera", "cognition", "vision", "mode", "timezone",
    "ctrl_c_shutdown",
    "local_console_enabled", "local_console_directory",
}
_COGNITION_KEYS = {"model", "openai_compatible"}
_COMPATIBLE_KEYS = {
    "model", "base_url", "api_key_env", "request_timeout_seconds", "tool_calling",
    "image_input", "parallel_tool_calls_mode",
}
_INITIATIVE_KEYS = {
    "enabled", "platform_attention", "actions", "messages", "continuation",
    "goal_closure",
}
_VOICE_KEYS = {
    "enabled", "wake_word_enabled", "wake_words", "initial_timeout_seconds",
    "followup_timeout_seconds", "tts", "fallback_tts", "piper_model", "openai_tts_model",
    "openai_tts_voice",
    "elevenlabs_tts_model", "elevenlabs_tts_voice_id", "elevenlabs_tts_speed",
}
_EARCONS_KEYS = {"enabled"}
_MEMORY_KEYS = {"enabled", "database_path"}
_CONVERSATION_HISTORY_KEYS = {"enabled", "database_path"}
_JOBS_KEYS = {
    "enabled", "database_path", "auto_continue", "heartbeat_seconds", "review_operator_goals",
    "max_auto_steps", "max_concurrent_work",
    "scheduler_poll_seconds",
    "simulation_daily_cpu_s", "simulation_daily_wall_s", "simulation_daily_usd",
    "findings_context_selection_enabled", "shared_reads_enabled",
}
_INTERACTION_KEYS = {"environment"}
_SMS_KEYS = {"enabled", "backend", "bind_host", "bind_port", "webhook_path"}
_POWER_KEYS = {"interval_seconds", "attention_voltage_v", "recovery_voltage_v"}
_ENUMS = {
    "runtime.hardware": {"auto", "virtual", "host", "fusion-hat"},
    "runtime.camera": {"auto", "none", "picamera2"},
    "runtime.cognition": {"none", "openai-responses", "openai-compatible"},
    "runtime.vision": {"none", "openai-responses", "configured"},
    "runtime.mode": {"run", "console", "diagnostics"},
    "runtime.ctrl_c_shutdown": {"auto", "enabled", "disabled"},
    "interaction.environment": {"workstation", "companion", "unattended", "remote"},
}


def _simulation_daily(jobs: dict) -> DailyLimits:
    defaults = DailyLimits()
    cpu = jobs.get("simulation_daily_cpu_s", defaults.cpu_s)
    wall = jobs.get("simulation_daily_wall_s", defaults.wall_s)
    for name, value in (("cpu", cpu), ("wall", wall)):
        if type(value) is not int or not 0 <= value <= 86400:
            raise ConfigurationError(f"jobs.simulation_daily_{name}_s must be an integer from 0 to 86400")
    raw = jobs.get("simulation_daily_usd")
    usd = parse_usd(str(raw) if type(raw) is float else raw)
    if raw is not None and usd is None:
        raise ConfigurationError("jobs.simulation_daily_usd must be a nonnegative decimal amount")
    return DailyLimits(cpu, wall, usd)


def load_runtime_config(path: Path) -> RuntimeFileConfiguration:
    """Load one strict TOML file without applying cross-field dependencies."""
    try:
        if not path.is_file():
            raise ConfigurationError(f"configuration file not found: {path}")
        with path.open("rb") as config_file:
            data = tomllib.load(config_file)
    except ConfigurationError:
        raise
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigurationError(f"invalid configuration {path}: {error}") from error

    if not isinstance(data, dict):
        raise ConfigurationError(f"invalid configuration {path}: expected a TOML table")
    _reject_unknown(data, {"runtime", "cognition", "vision", "initiative", "voice", "earcons", "memory", "conversation_history", "conversation_media", "jobs", "interaction", "sms", "power"})
    runtime = _table(data, "runtime")
    cognition = _table(data, "cognition")
    initiative = _table(data, "initiative")
    voice = _table(data, "voice")
    earcons = _table(data, "earcons")
    memory = _table(data, "memory")
    conversation_history = _table(data, "conversation_history")
    jobs = _table(data, "jobs")
    interaction = _table(data, "interaction")
    sms = _table(data, "sms")
    power = _table(data, "power")
    _reject_unknown(runtime, _RUNTIME_KEYS, "runtime")
    _reject_unknown(cognition, _COGNITION_KEYS, "cognition")
    compatible_values = _table(cognition, "openai_compatible")
    _reject_unknown(compatible_values, _COMPATIBLE_KEYS, "cognition.openai_compatible")
    compatible = OpenAICompatibleConfig(**compatible_values)
    validate_compatible_config(compatible, complete=False)
    vision_values = _table(data, "vision")
    _reject_unknown(vision_values, {"request_timeout_seconds", "backends", "max_images", "max_total_bytes", "max_total_pixels"}, "vision")
    entries = vision_values.get("backends", [])
    if not isinstance(entries, list) or ("backends" in vision_values and not entries):
        raise ConfigurationError("vision.backends must be a non-empty array of tables")
    vision_backends = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ConfigurationError("vision.backends must be an array of tables")
        _reject_unknown(entry, {"backend", "model", "api_key_env", "base_url", "request_timeout_seconds"}, "vision.backends")
        if not {"backend", "model", "api_key_env"} <= entry.keys():
            raise ConfigurationError("each vision backend requires backend, model, and api_key_env")
        vision_backends.append(VisionBackendConfig(**entry))
    try:
        limits = ImageLimits(**{key: vision_values[key] for key in ("max_images", "max_total_bytes", "max_total_pixels") if key in vision_values})
        media_values = dict(_table(data, "conversation_media"))
        _reject_unknown(media_values, set(MediaRetentionConfiguration.__dataclass_fields__), "conversation_media")
        if "database_path" in media_values:
            if not isinstance(media_values["database_path"], str) or not media_values["database_path"].strip():
                raise ValueError("conversation_media.database_path must be a nonempty string")
            media_values["database_path"] = Path(media_values["database_path"]).expanduser()
            if not media_values["database_path"].is_absolute():
                media_values["database_path"] = path.parent / media_values["database_path"]
        media_config = MediaRetentionConfiguration(**media_values)
    except (ValueError, TypeError) as error:
        raise ConfigurationError(str(error)) from error
    vision = VisionConfiguration(vision_values.get("request_timeout_seconds", 30.0), tuple(vision_backends), limits)
    validate_vision_configuration(vision)
    _reject_unknown(initiative, _INITIATIVE_KEYS, "initiative")
    _reject_unknown(voice, _VOICE_KEYS, "voice")
    _reject_unknown(earcons, _EARCONS_KEYS, "earcons")
    _reject_unknown(memory, _MEMORY_KEYS, "memory")
    _reject_unknown(conversation_history, _CONVERSATION_HISTORY_KEYS, "conversation_history")
    _reject_unknown(jobs, _JOBS_KEYS, "jobs")
    _reject_unknown(interaction, _INTERACTION_KEYS, "interaction")
    _reject_unknown(sms, _SMS_KEYS, "sms")
    _reject_unknown(power, _POWER_KEYS, "power")

    cognition_model = cognition.get("model")
    if cognition_model is not None:
        if not isinstance(cognition_model, str) or not cognition_model.strip():
            raise ConfigurationError("cognition.model must be a non-empty string")
        cognition_model = cognition_model.strip()

    power_values = {
        "interval_seconds": power.get("interval_seconds", 30.0),
        "attention_voltage_v": power.get("attention_voltage_v", 7.4),
        "recovery_voltage_v": power.get("recovery_voltage_v", 7.7),
    }
    for key, value in power_values.items():
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            raise ConfigurationError(f"power.{key} must be a finite number")
        power_values[key] = float(value)
    if power_values["interval_seconds"] <= 0:
        raise ConfigurationError("power.interval_seconds must be positive")
    if power_values["recovery_voltage_v"] <= power_values["attention_voltage_v"]:
        raise ConfigurationError(
            "power.recovery_voltage_v must exceed power.attention_voltage_v"
        )

    if "enabled" in sms and not isinstance(sms["enabled"], bool):
        raise ConfigurationError("sms.enabled must be boolean")
    backend = sms.get("backend", "twilio")
    if backend != "twilio":
        raise ConfigurationError("sms.backend must be 'twilio'")
    bind_host = sms.get("bind_host", "127.0.0.1")
    if not isinstance(bind_host, str) or not bind_host.strip():
        raise ConfigurationError("sms.bind_host must be a non-empty string")
    bind_port = sms.get("bind_port", 8080)
    if isinstance(bind_port, bool) or not isinstance(bind_port, int) or not 1 <= bind_port <= 65535:
        raise ConfigurationError("sms.bind_port must be an integer from 1 to 65535")
    webhook_path = sms.get("webhook_path", "/sms")
    if not isinstance(webhook_path, str) or not webhook_path.startswith("/"):
        raise ConfigurationError("sms.webhook_path must begin with /")

    if "environment" in interaction:
        value = interaction["environment"]
        if not isinstance(value, str):
            raise ConfigurationError("interaction.environment must be a string")
        choices = _ENUMS["interaction.environment"]
        if value not in choices:
            raise ConfigurationError(
                f"unsupported value for interaction.environment: {value!r} "
                f"(choose from {', '.join(sorted(choices))})"
            )

    if "enabled" in memory and not isinstance(memory["enabled"], bool):
        raise ConfigurationError("memory.enabled must be boolean")
    if "database_path" in memory and not isinstance(memory["database_path"], str):
        raise ConfigurationError("memory.database_path must be a string")
    memory_enabled = memory.get("enabled", False)
    configured_path = memory.get("database_path")
    if memory_enabled and (configured_path is None or not configured_path.strip()):
        raise ConfigurationError(
            "memory.database_path must be a non-empty string when memory is enabled"
        )
    database_path = None
    if configured_path is not None and configured_path.strip():
        database_path = Path(configured_path).expanduser()
        if not database_path.is_absolute():
            database_path = (path.parent / database_path).resolve()

    if ("enabled" in conversation_history
            and not isinstance(conversation_history["enabled"], bool)):
        raise ConfigurationError("conversation_history.enabled must be boolean")
    if ("database_path" in conversation_history
            and not isinstance(conversation_history["database_path"], str)):
        raise ConfigurationError("conversation_history.database_path must be a string")
    conversation_history_enabled = conversation_history.get("enabled", False)
    conversation_history_configured_path = conversation_history.get("database_path")
    if conversation_history_enabled and (
        conversation_history_configured_path is None
        or not conversation_history_configured_path.strip()
    ):
        raise ConfigurationError(
            "conversation_history.database_path must be a non-empty string when enabled"
        )
    conversation_history_database_path = None
    if (conversation_history_configured_path is not None
            and conversation_history_configured_path.strip()):
        conversation_history_database_path = Path(
            conversation_history_configured_path
        ).expanduser()
        if not conversation_history_database_path.is_absolute():
            conversation_history_database_path = (
                path.parent / conversation_history_database_path
            ).resolve()

    if "enabled" in jobs and not isinstance(jobs["enabled"], bool):
        raise ConfigurationError("jobs.enabled must be boolean")
    if "database_path" in jobs and not isinstance(jobs["database_path"], str):
        raise ConfigurationError("jobs.database_path must be a string")
    if not isinstance(jobs.get("review_operator_goals", False), bool):
        raise ConfigurationError("jobs.review_operator_goals must be boolean")
    if "auto_continue" in jobs and not isinstance(jobs["auto_continue"], bool):
        raise ConfigurationError("jobs.auto_continue must be boolean")
    if ("findings_context_selection_enabled" in jobs
            and not isinstance(jobs["findings_context_selection_enabled"], bool)):
        raise ConfigurationError("jobs.findings_context_selection_enabled must be boolean")
    if "shared_reads_enabled" in jobs and type(jobs["shared_reads_enabled"]) is not bool:
        raise ConfigurationError("jobs.shared_reads_enabled must be boolean")
    heartbeat_seconds = jobs.get("heartbeat_seconds", 30.0)
    if (isinstance(heartbeat_seconds, bool)
            or not isinstance(heartbeat_seconds, (int, float))
            or not math.isfinite(heartbeat_seconds) or heartbeat_seconds <= 0):
        raise ConfigurationError("jobs.heartbeat_seconds must be a positive number")
    max_auto_steps = jobs.get("max_auto_steps", 3)
    if (isinstance(max_auto_steps, bool) or not isinstance(max_auto_steps, int)
            or max_auto_steps <= 0):
        raise ConfigurationError("jobs.max_auto_steps must be a positive integer")
    max_concurrent_work = jobs.get("max_concurrent_work", 1)
    if (isinstance(max_concurrent_work, bool)
            or not isinstance(max_concurrent_work, int)
            or not 1 <= max_concurrent_work <= 256):
        raise ConfigurationError("jobs.max_concurrent_work must be an integer from 1 to 256")
    scheduler_poll_seconds = jobs.get("scheduler_poll_seconds", 30.0)
    if (isinstance(scheduler_poll_seconds, bool)
            or not isinstance(scheduler_poll_seconds, (int, float))
            or not math.isfinite(scheduler_poll_seconds)
            or scheduler_poll_seconds <= 0):
        raise ConfigurationError("jobs.scheduler_poll_seconds must be a positive number")
    jobs_enabled = jobs.get("enabled", False)
    jobs_configured_path = jobs.get("database_path")
    if jobs_enabled and (jobs_configured_path is None or not jobs_configured_path.strip()):
        raise ConfigurationError(
            "jobs.database_path must be a non-empty string when jobs are enabled"
        )
    jobs_database_path = None
    if jobs_configured_path is not None and jobs_configured_path.strip():
        jobs_database_path = Path(jobs_configured_path).expanduser()
        if not jobs_database_path.is_absolute():
            jobs_database_path = (path.parent / jobs_database_path).resolve()

    for key, value in runtime.items():
        name = f"runtime.{key}"
        if key == "daily_usd":
            runtime[key] = parse_usd(str(value) if type(value) is float else value)
            if runtime[key] is None:
                raise ConfigurationError("runtime.daily_usd must be a nonnegative decimal amount")
            continue
        if key == "local_console_enabled":
            if type(value) is not bool:
                raise ConfigurationError(f"{name} must be boolean")
            continue
        if key == "local_console_directory":
            if (not isinstance(value, str) or not value.strip()
                    or not Path(value).is_absolute() or '..' in Path(value).parts):
                raise ConfigurationError(f"{name} must be an absolute directory without '..'")
            continue
        if not isinstance(value, str):
            raise ConfigurationError(f"{name} must be a string")
        choices = _ENUMS.get(name)
        if choices is not None and value not in choices:
            raise ConfigurationError(
                f"unsupported value for {name}: {value!r} "
                f"(choose from {', '.join(sorted(choices))})"
            )
        if key in ("charter", "operating_principles") and (not value.strip() or "\0" in value):
            raise ConfigurationError(f"{name} must be a nonempty file path")
        if key == "timezone":
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise ConfigurationError(
                    f"unknown IANA timezone for runtime.timezone: {value!r}"
                ) from error
    for key, value in initiative.items():
        if not isinstance(value, bool):
            raise ConfigurationError(f"initiative.{key} must be boolean")
    if "enabled" in voice and not isinstance(voice["enabled"], bool):
        raise ConfigurationError("voice.enabled must be boolean")
    if "enabled" in earcons and not isinstance(earcons["enabled"], bool):
        raise ConfigurationError("earcons.enabled must be boolean")
    if "wake_word_enabled" in voice and not isinstance(
        voice["wake_word_enabled"], bool
    ):
        raise ConfigurationError("voice.wake_word_enabled must be boolean")
    if "wake_words" in voice:
        wake_words = voice["wake_words"]
        if not isinstance(wake_words, list) or not wake_words:
            raise ConfigurationError("voice.wake_words must be a non-empty list")
        if any(
            not isinstance(wake_word, str) or not wake_word.strip()
            for wake_word in wake_words
        ):
            raise ConfigurationError(
                "voice.wake_words entries must be non-empty strings"
            )
    if "tts" in voice:
        if not isinstance(voice["tts"], str):
            raise ConfigurationError("voice.tts must be a string")
        if voice["tts"] not in {"elevenlabs", "espeak", "openai", "piper"}:
            raise ConfigurationError(
                f"unsupported value for voice.tts: {voice['tts']!r} "
                "(choose from elevenlabs, espeak, openai, piper)"
            )
    if "fallback_tts" in voice:
        if not isinstance(voice["fallback_tts"], str):
            raise ConfigurationError("voice.fallback_tts must be a string")
        if voice["fallback_tts"] not in {"none", "espeak"}:
            raise ConfigurationError(
                "unsupported value for voice.fallback_tts: "
                f"{voice['fallback_tts']!r} (choose from espeak, none)"
            )
        if voice.get("tts") == "espeak" and voice["fallback_tts"] == "espeak":
            raise ConfigurationError("voice.fallback_tts cannot equal primary espeak")
    if "piper_model" in voice and not isinstance(voice["piper_model"], str):
        raise ConfigurationError("voice.piper_model must be a string")
    for key in ("openai_tts_model", "openai_tts_voice"):
        if key in voice and not isinstance(voice[key], str):
            raise ConfigurationError(f"voice.{key} must be a string")
    for key in ("elevenlabs_tts_model", "elevenlabs_tts_voice_id"):
        if key in voice and not isinstance(voice[key], str):
            raise ConfigurationError(f"voice.{key} must be a string")
    if "elevenlabs_tts_speed" in voice:
        speed = voice["elevenlabs_tts_speed"]
        if isinstance(speed, bool) or not isinstance(speed, (int, float)):
            raise ConfigurationError(
                "voice.elevenlabs_tts_speed must be a number from 0.7 to 1.2"
            )
        if not math.isfinite(speed) or not 0.7 <= speed <= 1.2:
            raise ConfigurationError(
                "voice.elevenlabs_tts_speed must be from 0.7 to 1.2"
            )
        voice["elevenlabs_tts_speed"] = float(speed)
    for key in ("initial_timeout_seconds", "followup_timeout_seconds"):
        if key in voice and (isinstance(voice[key], bool) or not isinstance(voice[key], (int, float)) or voice[key] <= 0):
            raise ConfigurationError(f"voice.{key} must be a positive number")

    return RuntimeFileConfiguration(
        RuntimeFileConfig(**runtime), CognitionFileConfig(cognition_model, compatible),
        InitiativeFileConfig(**initiative),
        VoiceFileConfig(**voice), EarconsFileConfig(earcons.get("enabled", True)),
        MemoryFileConfig(memory_enabled, database_path),
        ConversationHistoryFileConfig(
            conversation_history_enabled, conversation_history_database_path
        ),
        JobsFileConfig(
            jobs_enabled, jobs_database_path, jobs.get("auto_continue", False),
            float(heartbeat_seconds), max_auto_steps, max_concurrent_work,
            float(scheduler_poll_seconds),
            jobs.get("shared_reads_enabled", False),
            jobs.get("findings_context_selection_enabled", False),
            simulation_daily=_simulation_daily(jobs),
            review_operator_goals=jobs.get("review_operator_goals", False),
        ),
        InteractionFileConfig(**interaction),
        SmsFileConfig(sms.get("enabled", False), backend, bind_host, bind_port, webhook_path),
        PowerFileConfig(**power_values),
        vision,
        media_config,
    )


def resolve_launch_configuration(
    cli_values: object, file_config: RuntimeFileConfiguration | None = None
) -> LaunchConfiguration:
    """Merge explicit CLI values over file values and historical defaults."""
    file_config = file_config or RuntimeFileConfiguration()
    runtime = file_config.runtime
    cognition = file_config.cognition
    initiative = file_config.initiative
    voice = file_config.voice
    earcons = file_config.earcons
    memory = file_config.memory
    conversation_history = file_config.conversation_history
    jobs = file_config.jobs
    interaction = file_config.interaction
    sms = file_config.sms
    power = file_config.power

    def scalar(name: str, configured: object, historical: object) -> object:
        explicit = getattr(cli_values, name, None)
        return explicit if explicit is not None else (
            configured if configured is not None else historical
        )

    cli_mode = getattr(cli_values, "mode", None)
    if cli_mode is None:
        cli_mode = "console" if getattr(cli_values, "console", None) else (
            "diagnostics" if getattr(cli_values, "diagnostics", None) else None
        )
    mode = cli_mode or runtime.mode or HISTORICAL_DEFAULTS.mode

    def opt_in(name: str, configured: bool | None, historical: bool) -> bool:
        explicit = getattr(cli_values, name, None)
        return True if explicit is True else (
            configured if configured is not None else historical
        )

    backend = scalar("cognition", runtime.cognition, HISTORICAL_DEFAULTS.cognition)
    vision = scalar("vision", runtime.vision, "configured" if file_config.vision.backends else "none")
    if file_config.vision.backends and vision not in ("none", "configured"):
        raise ConfigurationError("vision.backends requires vision = 'configured' or 'none'; --vision openai-responses cannot discard the configured chain")
    if vision == "configured" and not file_config.vision.backends:
        raise ConfigurationError("vision = 'configured' requires vision.backends")
    local_console_directory = scalar(
        "local_console_directory", runtime.local_console_directory, None)
    compatible = OpenAICompatibleConfig(**{
        name: scalar("compatible_" + name, getattr(cognition.openai_compatible, name), None)
        for name in _COMPATIBLE_KEYS
    })
    model = scalar(
        "cognition_model", compatible.model if backend == "openai-compatible" else cognition.model,
        None if backend == "openai-compatible" else
        (os.environ.get("OPENAI_MODEL", "").strip() or DEFAULT_COGNITION_MODEL),
    )

    return LaunchConfiguration(
        profile=scalar("profile", runtime.profile, HISTORICAL_DEFAULTS.profile),
        hardware=scalar("hardware", runtime.hardware, HISTORICAL_DEFAULTS.hardware),
        camera=scalar("camera", runtime.camera, HISTORICAL_DEFAULTS.camera),
        cognition=backend,
        cognition_model=model,
        cognition_openai_compatible=compatible,
        vision=vision,
        vision_configuration=file_config.vision,
        conversation_media=file_config.conversation_media,
        mode=mode,
        ctrl_c_shutdown=scalar("ctrl_c_shutdown", runtime.ctrl_c_shutdown, "auto"),
        local_console_enabled=scalar("local_console_enabled", runtime.local_console_enabled, True),
        local_console_directory=(Path(local_console_directory)
                                 if local_console_directory is not None else None),
        timezone=runtime.timezone or HISTORICAL_DEFAULTS.timezone,
        interaction_environment=(interaction.environment
                                 or HISTORICAL_DEFAULTS.interaction_environment),
        initiative=opt_in("initiative", initiative.enabled, False),
        initiative_platform_attention=opt_in(
            "initiative_platform_attention", initiative.platform_attention, False
        ),
        initiative_actions=opt_in("initiative_actions", initiative.actions, False),
        initiative_messages=opt_in("initiative_messages", initiative.messages, False),
        initiative_continuation=opt_in(
            "initiative_continuation", initiative.continuation, False
        ),
        initiative_goal_closure=opt_in(
            "initiative_goal_closure", initiative.goal_closure, False
        ),
        voice_enabled=opt_in("voice", voice.enabled, False),
        voice_wake_word_enabled=voice.wake_word_enabled or False,
        voice_wake_words=voice.wake_words or ["mira"],
        voice_tts=scalar("tts", voice.tts, "espeak"),
        voice_fallback_tts=scalar("fallback_tts", voice.fallback_tts, "none"),
        voice_piper_model=scalar("piper_model", voice.piper_model, None),
        voice_openai_tts_model=scalar(
            "openai_tts_model", voice.openai_tts_model, "gpt-4o-mini-tts"
        ),
        voice_openai_tts_voice=scalar(
            "openai_tts_voice", voice.openai_tts_voice, "cedar"
        ),
        voice_elevenlabs_tts_model=scalar(
            "elevenlabs_tts_model", voice.elevenlabs_tts_model,
            "eleven_flash_v2_5",
        ),
        voice_elevenlabs_tts_voice_id=scalar(
            "elevenlabs_tts_voice_id", voice.elevenlabs_tts_voice_id, None
        ),
        voice_elevenlabs_tts_speed=scalar(
            "elevenlabs_tts_speed", voice.elevenlabs_tts_speed, 1.0
        ),
        voice_initial_timeout_seconds=(voice.initial_timeout_seconds if voice.initial_timeout_seconds is not None else 18.0),
        voice_followup_timeout_seconds=(voice.followup_timeout_seconds if voice.followup_timeout_seconds is not None else 10.0),
        earcons_enabled=(
            False if getattr(cli_values, "no_earcons", False) is True
            else earcons.enabled
        ),
        memory_enabled=memory.enabled,
        memory_database_path=memory.database_path if memory.enabled else None,
        conversation_history_enabled=conversation_history.enabled,
        conversation_history_database_path=(
            conversation_history.database_path if conversation_history.enabled else None
        ),
        jobs_enabled=jobs.enabled,
        jobs_database_path=jobs.database_path if jobs.enabled else None,
        jobs_auto_continue=jobs.auto_continue,
        review_operator_goals=jobs.review_operator_goals,
        jobs_heartbeat_seconds=jobs.heartbeat_seconds,
        jobs_max_auto_steps=jobs.max_auto_steps,
        simulation_daily=jobs.simulation_daily,
        daily_usd=runtime.daily_usd,
        jobs_max_concurrent_work=scalar(
            "jobs_max_concurrent_work", jobs.max_concurrent_work, 1),
        jobs_scheduler_poll_seconds=jobs.scheduler_poll_seconds,
        shared_reads_enabled=jobs.shared_reads_enabled,
        findings_context_selection_enabled=jobs.findings_context_selection_enabled,
        sms_enabled=opt_in("sms", sms.enabled, False),
        sms_backend=sms.backend,
        sms_bind_host=sms.bind_host,
        sms_bind_port=sms.bind_port,
        sms_webhook_path=sms.webhook_path,
        power_interval_seconds=power.interval_seconds,
        power_attention_voltage_v=power.attention_voltage_v,
        power_recovery_voltage_v=power.recovery_voltage_v,
    )


def _table(data: dict[str, object], name: str) -> dict[str, object]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigurationError(f"configuration section {name} must be a table")
    return value


def _reject_unknown(
    values: dict[str, object], allowed: set[str], prefix: str | None = None
) -> None:
    unknown = values.keys() - allowed
    if unknown:
        key = sorted(unknown)[0]
        qualified = f"{prefix}.{key}" if prefix else key
        raise ConfigurationError(f"unknown configuration key: {qualified}")
