"""Command-line interface for the runtime."""

import argparse
import hashlib
import asyncio
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import replace
import logging
import math
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any, Coroutine

from embodied_runtime.launch_identity import LaunchIdentity
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.app import (
    ApplicationOptions, LifecycleState, RobotApplication, RuntimeSummary,
)
from embodied_runtime.earcons import EarconPlayer, FusionHatEarconOutput
from embodied_runtime.body.virtual import VirtualBodyBackend
from embodied_runtime.cognition import TextCognitionBackend
from embodied_runtime.cognition.factory import (
    add_compatible_arguments, create_cognition_backend, validate_cognition_configuration,
)
from embodied_runtime.conversation_history import SQLiteConversationHistoryStore
from embodied_runtime.conversation_media import ConversationMediaStore, MediaRetentionConfiguration
from embodied_runtime.console import AsyncLineTerminal, RuntimeConsole, run_console_session
from embodied_runtime.console_protocol import ConsoleConnectionError
from embodied_runtime.console_server import LocalConsoleServer
from embodied_runtime.config import (
    ConfigurationError, LaunchConfiguration, load_runtime_config,
    resolve_launch_configuration,
)
from embodied_runtime.hardware.base import HardwareBackend
from embodied_runtime.hardware.fusion_hat import (
    FusionHatHardwareBackend,
    FusionHatUnavailableError,
    SERVO_CENTER_PULSE_US,
    SERVO_PERIOD_US,
    normalize_pwm_channel,
)
from embodied_runtime.hardware.host import HostHardwareBackend
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.logging_config import configure_logging
from embodied_runtime.run_history import (
    DEFAULT_HISTORY_ROOT, RunHistory, RunHistoryEvidenceReader, RunHistorySetupError,
    start_run,
)
from embodied_runtime.sms import TwilioSmsService, TwilioSmsSettings
from embodied_runtime.observability import RunObservability
from embodied_runtime.expenditure import Ledger
from embodied_runtime.pricing import BUILT_IN_PRICING
from embodied_runtime.memory import SQLiteMemoryStore
from embodied_runtime.jobs import (
    FilesystemJobWorkspaceStore, SQLiteJobStore, workspace_root_for_database,
)
from embodied_runtime.interaction import (
    ConsoleOperatorMessageChannel, InteractionChannel, InteractionEnvironment,
    OperatorDeliveryDestination, OperatorDeliveryRoute,
    OperatorDeliveryRouteCatalog,
)
from embodied_runtime.profile import DEFAULT_PROFILES_DIRECTORY, ProfileLoadError, RobotProfile, load_profile
from embodied_runtime.resources import ResourceArbiter
from embodied_runtime.reflexes import PresenceCenteringReflex
from embodied_runtime.platform import PlatformMonitorPolicy, PlatformSnapshot
from embodied_runtime.power import PowerMonitorPolicy
from embodied_runtime.perception import VisualPerceptionBackend
from embodied_runtime.sensing.camera import CameraBackend
from embodied_runtime.sensing.camera.picamera2 import (
    Picamera2CameraBackend,
    Picamera2UnavailableError,
)
from embodied_runtime.voice import (
    FusionHatEspeakTTSProvider,
    FusionHatElevenLabsTTSProvider,
    FusionHatOpenAITTSProvider,
    FusionHatPiperTTSProvider,
    FusionHatVoiceProvider,
    FallbackTextToSpeechProvider,
    OpenAITTSUnavailableError,
    ElevenLabsTTSUnavailableError,
    PiperTTSUnavailableError,
    VoiceSessionPolicy,
)

LOGGER = logging.getLogger(__name__)


def _live_non_daemon_thread_names(
    threads: Sequence[threading.Thread],
    *,
    current: threading.Thread,
    main_thread: threading.Thread,
) -> tuple[str, ...]:
    """Return bounded process-exit-relevant thread metadata."""
    return tuple(sorted(
        thread.name for thread in threads
        if thread is not current and thread is not main_thread
        and thread.is_alive() and not thread.daemon
    ))


def _run_with_asyncio_cleanup(coroutine: Coroutine[Any, Any, int]) -> int:
    """Run the application while exposing asyncio's otherwise hidden cleanup tail."""
    runner = asyncio.Runner()
    try:
        result = runner.run(coroutine)
        LOGGER.info("[PROCESS] application_coroutine status=completed")
        return result
    finally:
        LOGGER.info("[PROCESS] asyncio_cleanup status=started")
        started = time.perf_counter()
        runner.close()
        duration_ms = (time.perf_counter() - started) * 1000
        LOGGER.info(
            "[PROCESS] asyncio_cleanup status=completed duration_ms=%.1f",
            duration_ms,
        )
        names = _live_non_daemon_thread_names(
            threading.enumerate(),
            current=threading.current_thread(),
            main_thread=threading.main_thread(),
        )
        LOGGER.info(
            "[PROCESS] threads non_daemon_alive=%s names=%s",
            len(names),
            ",".join(names) or "none",
        )


def build_parser(*, explicit_configurable_values: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run an embodied agent profile")
    parser.add_argument("startup_prompt", nargs="?", help="additional operator instructions")
    def configurable_default(historical: object) -> object:
        return None if explicit_configurable_values else historical

    parser.add_argument("--config", type=Path, help="startup TOML configuration path")
    parser.add_argument("--profiles-directory", type=Path, default=DEFAULT_PROFILES_DIRECTORY,
                        help="look up <profile>.toml in this directory")
    parser.add_argument("--charter", type=Path, help="UTF-8 charter file")
    parser.add_argument("--operating-principles", type=Path, help="UTF-8 principles file")
    parser.add_argument("--state-directory", type=Path,
                        help="isolate enabled databases and history under this directory")
    parser.add_argument("--profile", default=configurable_default("mira"),
                        help="robot profile identifier")
    parser.add_argument(
        "--hardware", choices=("auto", "virtual", "host", "fusion-hat"),
        default=configurable_default("virtual")
    )
    parser.add_argument("--camera", choices=("auto", "none", "picamera2"),
                        default=configurable_default("none"))
    parser.add_argument("--no-color", action="store_true",
                        help="disable ANSI colour in console and runtime logs")
    parser.add_argument("--local-console", action=argparse.BooleanOptionalAction,
                        dest="local_console_enabled", default=configurable_default(True),
                        help="enable the separately attachable local Unix console (default enabled)")
    parser.add_argument("--local-console-directory", type=Path,
                        help="absolute private directory for instance-unique console sockets")
    parser.add_argument(
        "--ctrl-c-shutdown", choices=("auto", "enabled", "disabled"),
        default=configurable_default("auto"),
        help="Ctrl+C shutdown policy (auto: disabled in console, enabled otherwise)",
    )
    parser.add_argument(
        "--no-earcons", action="store_true",
        help="disable semantic earcon chimes without disabling voice or TTS",
    )
    parser.add_argument(
        "--cognition", choices=("none", "openai-responses", "openai-compatible"),
        default=configurable_default("none")
    )
    parser.add_argument(
        "--cognition-model", type=_non_empty_string,
        default=configurable_default(None), metavar="MODEL",
        help="model used by the configured cognition backend",
    )
    add_compatible_arguments(parser)
    parser.add_argument(
        "--vision", choices=("none", "openai-responses", "configured"),
        default=configurable_default("none"),
    )
    parser.add_argument(
        "--voice", action="store_true", default=configurable_default(False),
        help="enable bounded Fusion HAT voice interaction",
    )
    parser.add_argument(
        "--sms", action="store_true", default=configurable_default(False),
        help="enable the configured inbound Twilio SMS transport",
    )
    parser.add_argument("--tts", choices=("espeak", "piper", "openai", "elevenlabs"),
                        default=configurable_default("espeak"))
    parser.add_argument("--fallback-tts", choices=("none", "espeak"),
                        default=configurable_default("none"))
    parser.add_argument("--piper-model", default=configurable_default(None),
                        help="path to a local Piper .onnx voice model")
    parser.add_argument(
        "--openai-tts-model", default=configurable_default("gpt-4o-mini-tts")
    )
    parser.add_argument(
        "--openai-tts-voice", default=configurable_default("cedar")
    )
    parser.add_argument(
        "--elevenlabs-tts-model", default=configurable_default("eleven_flash_v2_5")
    )
    parser.add_argument("--elevenlabs-tts-voice-id", default=None)
    parser.add_argument(
        "--elevenlabs-tts-speed", type=_elevenlabs_tts_speed,
        default=configurable_default(1.0),
    )
    parser.add_argument("--initiative", action="store_true",
                        default=configurable_default(False),
                        help="enable bounded goal-directed cognition initiative")
    parser.add_argument(
        "--initiative-platform-attention", action="store_true",
        default=configurable_default(False),
        help="also attend to platform condition transitions",
    )
    parser.add_argument(
        "--initiative-actions", action="store_true", default=configurable_default(False),
        help="allow initiative one bounded nonphysical semantic body action",
    )
    parser.add_argument(
        "--initiative-messages", action="store_true", default=configurable_default(False),
        help="allow initiative one bounded message to the operator",
    )
    parser.add_argument(
        "--initiative-continuation", action="store_true",
        default=configurable_default(False),
        help="allow one independent, distinct second initiative effect",
    )
    parser.add_argument(
        "--initiative-goal-closure", action="store_true",
        default=configurable_default(False),
        help="allow one post-effect evaluation to complete the same active goal",
    )
    parser.add_argument(
        "--jobs-max-concurrent-work", type=int, choices=range(1, 257),
        default=configurable_default(1),
        help="maximum concurrent bounded Job cognition tasks (1..256)",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--mode", choices=("run", "console", "diagnostics"),
        default=configurable_default(None),
        help="override the configured runtime mode",
    )
    modes.add_argument("--diagnostics", action="store_true",
                       default=configurable_default(False))
    modes.add_argument("--console", action="store_true",
                       default=configurable_default(False))
    parser.add_argument(
        "--fusion-servo-test",
        metavar="P0..P11",
        type=_pwm_channel,
        help="CAUTION: explicitly actuate one Fusion HAT bench-servo PWM channel",
    )
    parser.add_argument(
        "--fusion-battery-test",
        action="store_true",
        help="read Fusion HAT battery voltage once during diagnostics",
    )
    parser.add_argument(
        "--camera-test",
        metavar="OUTPUT_PATH",
        type=Path,
        help="capture exactly one JPEG to this path during diagnostics",
    )
    return parser


def parse_launch_arguments(
    argv: Sequence[str] | None = None,
) -> tuple[argparse.ArgumentParser, argparse.Namespace, LaunchConfiguration]:
    """Parse CLI presence, load config, and produce one effective launch."""
    parser = build_parser(explicit_configurable_values=True)
    args = parser.parse_args(argv)
    try:
        args.operator_limits = OperatorLimits.from_environment(os.environ)
    except ValueError as error:
        parser.error(str(error))
    file_config = None
    if args.config is not None:
        try:
            file_config = load_runtime_config(args.config)
        except ConfigurationError as error:
            parser.error(str(error))
    try:
        effective = resolve_launch_configuration(args, file_config)
    except ConfigurationError as error:
        parser.error(str(error))
    # Config defaults belong to the selected identity. Managed/external
    # profiles supply their own documents through explicit CLI arguments.
    if (file_config is not None and args.profiles_directory == DEFAULT_PROFILES_DIRECTORY
            and effective.profile == file_config.runtime.profile):
        for name in ("charter", "operating_principles"):
            configured = getattr(file_config.runtime, name)
            if configured is not None and getattr(args, name) is None:
                setattr(args, name, args.config.resolve().parent / configured)
    args.instruction_digests = {}
    sections = []
    for label, path in (("Charter", args.charter), ("Operating principles", args.operating_principles)):
        if path is None:
            continue
        if not path.is_file():
            parser.error(f"{label} must be a regular file: {path}")
        try:
            with path.open("rb") as stream:
                content = stream.read(65537)
            if len(content) > 65536:
                parser.error(f"{label} exceeds 64 KiB")
            body = content.decode("utf-8").strip()
        except (OSError, UnicodeError) as error:
            parser.error(f"Cannot read {label}: {error}")
        if not body or "\0" in body:
            parser.error(f"Invalid {label} file: {path}")
        args.instruction_digests[label] = hashlib.sha256(content).hexdigest()
        sections.append(f"{label}\n{body}")
    if sections:
        if args.startup_prompt:
            sections.append(args.startup_prompt)
        args.startup_prompt = "\n\n".join(sections)
    if args.state_directory is not None:
        root = args.state_directory.resolve()
        effective = replace(
            effective,
            memory_database_path=root / "memory.sqlite3" if effective.memory_enabled else None,
            jobs_database_path=root / "jobs.sqlite3" if effective.jobs_enabled else None,
            conversation_history_database_path=(
                root / "conversations.sqlite3" if effective.conversation_history_enabled else None
            ),
            conversation_media=replace(effective.conversation_media, database_path=root / "media.sqlite3"),
        )
    args.profile = effective.profile
    args.local_console_enabled = effective.local_console_enabled
    args.local_console_directory = effective.local_console_directory
    args.hardware = effective.hardware
    args.camera = effective.camera
    args.cognition = effective.cognition
    args.cognition_model = effective.cognition_model
    args.cognition_openai_compatible = effective.cognition_openai_compatible
    args.vision = effective.vision
    args.vision_configuration = effective.vision_configuration
    args.conversation_media = effective.conversation_media
    args.timezone = effective.timezone
    args.interaction_environment = effective.interaction_environment
    args.console = effective.mode == "console"
    args.diagnostics = effective.mode == "diagnostics"
    args.mode = effective.mode
    args.ctrl_c_shutdown = effective.ctrl_c_shutdown
    args.ctrl_c_shutdown_enabled = effective.ctrl_c_shutdown_enabled
    args.initiative = effective.initiative
    args.initiative_platform_attention = effective.initiative_platform_attention
    args.initiative_actions = effective.initiative_actions
    args.initiative_messages = effective.initiative_messages
    args.initiative_continuation = effective.initiative_continuation
    args.initiative_goal_closure = effective.initiative_goal_closure
    args.voice_enabled = effective.voice_enabled
    args.voice_wake_word_enabled = effective.voice_wake_word_enabled
    args.voice_wake_words = effective.voice_wake_words
    args.tts = effective.voice_tts
    args.fallback_tts = effective.voice_fallback_tts
    args.piper_model = effective.voice_piper_model
    args.openai_tts_model = effective.voice_openai_tts_model
    args.openai_tts_voice = effective.voice_openai_tts_voice
    args.elevenlabs_tts_model = effective.voice_elevenlabs_tts_model
    args.elevenlabs_tts_voice_id = effective.voice_elevenlabs_tts_voice_id
    args.elevenlabs_tts_speed = effective.voice_elevenlabs_tts_speed
    args.voice_initial_timeout_seconds = effective.voice_initial_timeout_seconds
    args.voice_followup_timeout_seconds = effective.voice_followup_timeout_seconds
    args.earcons_enabled = effective.earcons_enabled
    args.memory_enabled = effective.memory_enabled
    args.memory_database_path = effective.memory_database_path
    args.conversation_history_enabled = effective.conversation_history_enabled
    args.conversation_history_database_path = effective.conversation_history_database_path
    args.jobs_enabled = effective.jobs_enabled
    args.jobs_database_path = effective.jobs_database_path
    args.jobs_auto_continue = effective.jobs_auto_continue
    args.review_operator_goals = effective.review_operator_goals
    args.jobs_heartbeat_seconds = effective.jobs_heartbeat_seconds
    args.jobs_max_auto_steps = effective.jobs_max_auto_steps
    args.daily_usd = effective.daily_usd
    args.simulation_daily = effective.simulation_daily
    args.jobs_max_concurrent_work = effective.jobs_max_concurrent_work
    args.jobs_scheduler_poll_seconds = effective.jobs_scheduler_poll_seconds
    args.shared_reads_enabled = effective.shared_reads_enabled
    args.findings_context_selection_enabled = effective.findings_context_selection_enabled
    args.power_interval_seconds = effective.power_interval_seconds
    args.power_attention_voltage_v = effective.power_attention_voltage_v
    args.power_recovery_voltage_v = effective.power_recovery_voltage_v
    args.sms_enabled = effective.sms_enabled
    args.sms_backend = effective.sms_backend
    args.sms_bind_host = effective.sms_bind_host
    args.sms_bind_port = effective.sms_bind_port
    args.sms_webhook_path = effective.sms_webhook_path
    return parser, args, effective


def _pwm_channel(value: str) -> str:
    try:
        return normalize_pwm_channel(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _non_empty_string(value: str) -> str:
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("must be a non-empty string")
    return value


def _elevenlabs_tts_speed(value: str) -> float:
    try:
        speed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "ElevenLabs TTS speed must be a number from 0.7 to 1.2"
        ) from error
    if not math.isfinite(speed) or not 0.7 <= speed <= 1.2:
        raise argparse.ArgumentTypeError(
            "ElevenLabs TTS speed must be from 0.7 to 1.2"
        )
    return speed


def build_hardware_backend(args: argparse.Namespace) -> HardwareBackend:
    if args.hardware == "fusion-hat":
        return FusionHatHardwareBackend()
    if args.hardware == "host":
        return HostHardwareBackend()
    if args.hardware == "virtual":
        return VirtualHardwareBackend()
    fusion = FusionHatHardwareBackend()
    if fusion.sysfs.is_ready:
        resolved: HardwareBackend = fusion
    else:
        resolved = HostHardwareBackend()
    LOGGER.info("[HARDWARE] configured=auto resolved=%s", resolved.identifier)
    return resolved


def build_camera_backend(args: argparse.Namespace) -> CameraBackend | None:
    if args.camera == "picamera2":
        return Picamera2CameraBackend()
    if args.camera == "auto":
        camera = Picamera2CameraBackend()
        try:
            camera.start()
        except Picamera2UnavailableError as error:
            LOGGER.info(
                "[CAMERA] configured=auto resolved=none reason=%s",
                type(error).__name__,
            )
            return None
        LOGGER.info("[CAMERA] configured=auto resolved=%s", camera.identifier)
        return camera
    return None


def _stop_unowned_camera(camera: CameraBackend) -> None:
    """Release a probed camera without replacing the composition failure."""
    try:
        camera.stop()
    except BaseException:
        LOGGER.exception("[CAMERA] pre_application_cleanup_failed")


def build_cognition_backend(args: argparse.Namespace) -> TextCognitionBackend | None:
    from embodied_runtime.config import OpenAICompatibleConfig
    backend = create_cognition_backend(
        args.cognition, model=args.cognition_model,
        compatible=getattr(args, "cognition_openai_compatible", OpenAICompatibleConfig()),
    )
    if backend is not None:
        from embodied_runtime.config import VisionConfiguration
        backend.image_limits = getattr(args, "vision_configuration", VisionConfiguration()).image_limits
    return backend


def build_visual_perception_backend(
    args: argparse.Namespace,
) -> VisualPerceptionBackend | None:
    from embodied_runtime.config import VisionConfiguration
    from embodied_runtime.perception.factory import create_visual_perception_backend
    return create_visual_perception_backend(args.vision, getattr(args, "vision_configuration", VisionConfiguration()))


def build_persistent_memory_store(
    args: argparse.Namespace,
) -> SQLiteMemoryStore | None:
    """Construct the optional durable store at the launch composition boundary."""
    if not args.memory_enabled:
        return None
    args.memory_database_path.parent.mkdir(parents=True, exist_ok=True)
    return SQLiteMemoryStore(args.memory_database_path)


def build_conversation_history_store(
    args: argparse.Namespace,
) -> SQLiteConversationHistoryStore | None:
    """Construct optional dialogue continuity at the composition boundary."""
    if not args.conversation_history_enabled:
        return None
    args.conversation_history_database_path.parent.mkdir(parents=True, exist_ok=True)
    return SQLiteConversationHistoryStore(
        args.conversation_history_database_path,
        limits=getattr(args, "operator_limits", OperatorLimits()))


def build_job_store(args: argparse.Namespace) -> SQLiteJobStore | None:
    """Construct Jobs independently from the persistent-memory subsystem."""
    if not args.jobs_enabled:
        return None
    args.jobs_database_path.parent.mkdir(parents=True, exist_ok=True)
    return SQLiteJobStore(args.jobs_database_path)


def build_job_workspace_store(args: argparse.Namespace) -> FilesystemJobWorkspaceStore | None:
    """Construct the Job-owned Workspace from the configured Jobs database."""
    if not args.jobs_enabled:
        return None
    return FilesystemJobWorkspaceStore(
        workspace_root_for_database(args.jobs_database_path),
        limits=getattr(args, "operator_limits", OperatorLimits()))


def build_platform_monitor_policy(
    args: argparse.Namespace,
) -> PlatformMonitorPolicy | None:
    """Return the mode-specific monitor policy, preserving headless defaults."""
    if args.console:
        return PlatformMonitorPolicy(heartbeat_interval_seconds=None)
    return None


def build_text_to_speech_provider(
    args: argparse.Namespace, hardware: HardwareBackend | None = None,
    observability: RunObservability | None = None,
):
    """Build the selected physical speech adapter only when voice is available."""
    fusion_selected = (
        isinstance(hardware, FusionHatHardwareBackend)
        if hardware is not None else args.hardware == "fusion-hat"
    )
    if not (args.voice_enabled and fusion_selected):
        return None
    if args.tts == "piper":
        return FusionHatPiperTTSProvider(model_path=args.piper_model)
    if args.tts == "openai":
        return FusionHatOpenAITTSProvider(
            model=args.openai_tts_model, voice=args.openai_tts_voice
        )
    if args.tts == "elevenlabs":
        primary = FusionHatElevenLabsTTSProvider(
            model=args.elevenlabs_tts_model,
            voice_id=args.elevenlabs_tts_voice_id,
            speed=args.elevenlabs_tts_speed,
            observability=observability,
        )
        if getattr(args, "fallback_tts", "none") == "espeak":
            return FallbackTextToSpeechProvider(
                primary, FusionHatEspeakTTSProvider,
                observability=observability,
            )
        return primary
    return FusionHatEspeakTTSProvider()


def run_fusion_servo_test(
    hardware: FusionHatHardwareBackend,
    channel_name: str,
    *,
    sleeper=time.sleep,
) -> str:
    """Perform the sole explicit physical-output diagnostic."""
    channel = hardware.open_pwm_channel(channel_name)
    try:
        channel.disable()
        channel.enable()
        channel.set_period_us(SERVO_PERIOD_US)
        channel.set_pulse_width_us(SERVO_CENTER_PULSE_US)
        sleeper(0.5)
    finally:
        channel.close()
    return (
        f"[FUSION] servo_test channel={channel.name} "
        f"pulse_us={SERVO_CENTER_PULSE_US} period_us={SERVO_PERIOD_US} status=ok"
    )


def run_fusion_battery_test(hardware: FusionHatHardwareBackend) -> str:
    """Read and format one Fusion HAT+ battery-voltage measurement."""
    reading = hardware.read_battery_voltage()
    return (
        f"[BATTERY] voltage_uv={reading.voltage_uv} "
        f"battery_v={reading.battery_voltage:.3f}"
    )


def format_summary(summary: RuntimeSummary) -> str:
    capabilities = ",".join(summary.capabilities) or "none"
    return (
        f"[DIAG] profile={summary.profile_id} name={summary.profile_name!r} "
        f"hardware={summary.hardware_backend} "
        f"physical={str(summary.hardware_is_physical).lower()} "
        f"capabilities={capabilities} "
        f"startup_prompt_provided={str(summary.startup_prompt_provided).lower()} "
        f"lifecycle={summary.lifecycle_status}"
    )


def format_platform(snapshot: PlatformSnapshot) -> str:
    def value(item: object | None) -> str:
        return "unknown" if item is None or item == "" else str(item)

    def decimal(item: float | None, digits: int = 1) -> str:
        return "unknown" if item is None else f"{item:.{digits}f}"

    load_1m = snapshot.load_averages[0] if snapshot.load_averages else None
    mib = 1024 * 1024
    available_mb = (
        round(snapshot.memory_available_bytes / mib)
        if snapshot.memory_available_bytes is not None else None
    )
    total_mb = (
        round(snapshot.memory_total_bytes / mib)
        if snapshot.memory_total_bytes is not None else None
    )
    return (
        f"[PLATFORM] hostname={value(snapshot.hostname)} system={value(snapshot.system)} "
        f"release={value(snapshot.release)} machine={value(snapshot.machine)} "
        f"python={value(snapshot.python_version)} model={value(snapshot.model)!r} "
        f"uptime_s={decimal(snapshot.uptime_seconds)} load_1m={decimal(load_1m, 2)} "
        f"memory_available_mb={value(available_mb)} memory_total_mb={value(total_mb)} "
        f"cpu_temp_c={decimal(snapshot.cpu_temperature_celsius)}"
    )


async def _run_console_application(
    application: RobotApplication, terminal: AsyncLineTerminal,
    message_channel: ConsoleOperatorMessageChannel | None,
    history_root: Path = DEFAULT_HISTORY_ROOT,
    *, cleanup_started: asyncio.Event | None = None,
    local_console: LocalConsoleServer | None = None,
) -> int:
    """Own the console's interrupt and cleanup lifecycle in one boundary."""
    try:
        await application.start()
        if local_console is not None:
            await local_console.start()
        LOGGER.info("[CONSOLE] mode=local status=ready")
        await run_console_session(
            local_console.console if local_console is not None else RuntimeConsole(application, history_root=history_root),
            terminal,
            message_channel,
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        # SIGINT is translated to task cancellation by modern asyncio, while
        # some selector/platform combinations surface KeyboardInterrupt here.
        LOGGER.info("[APP] interrupted")
        raise
    finally:
        if cleanup_started is not None:
            cleanup_started.set()
        try:
            if local_console is not None:
                await local_console.close()
        finally:
            await application.stop()
    return 0


async def _run_application(
    args: argparse.Namespace, profile: RobotProfile,
    history_root: Path = DEFAULT_HISTORY_ROOT,
    history_evidence: RunHistoryEvidenceReader | None = None,
    observability: RunObservability | None = None,
    shutdown_requested: asyncio.Event | None = None,
    terminal: AsyncLineTerminal | None = None,
    cleanup_started: asyncio.Event | None = None,
) -> int:
    hardware = build_hardware_backend(args)
    camera = build_camera_backend(args)
    with ExitStack() as composition_cleanup:
        if args.camera == "auto" and camera is not None:
            composition_cleanup.callback(_stop_unowned_camera, camera)
        cognition = build_cognition_backend(args)
        vision = build_visual_perception_backend(args)
        application: RobotApplication | None = None
        media_store = None
        media_config = getattr(args, "conversation_media", MediaRetentionConfiguration())
        if media_config.enabled:
            try:
                media_store = ConversationMediaStore(media_config)
                composition_cleanup.callback(media_store.close)
            except Exception as error:
                LOGGER.warning("[MEDIA] persistence status=unavailable error=%s", type(error).__name__)
        sms_service = None
        if args.sms_enabled:
            settings = TwilioSmsSettings.from_environment(
                bind_host=args.sms_bind_host, bind_port=args.sms_bind_port,
                webhook_path=args.sms_webhook_path,
            )

            async def request_sms_cognition(message: str, **kwargs: object) -> str:
                assert application is not None
                return await application.request_cognition(message, **kwargs)

            async def sms_inventory(envelope):
                from .lab_dialogue import sms
                assert application is not None
                return await sms(application.profile.identifier, envelope)

            sms_service = TwilioSmsService(settings, request_sms_cognition,
                inventory_handler=(sms_inventory if os.getenv("LAB_CONVERSATION") in ("console", "both") else None),
                image_limits=args.vision_configuration.image_limits, media_store=media_store)
        console_route_enabled = args.console or (args.local_console_enabled and not args.diagnostics)
        message_channel = ConsoleOperatorMessageChannel() if console_route_enabled else None
        routes: list[OperatorDeliveryRoute] = []
        if message_channel is not None:
            routes.append(OperatorDeliveryRoute(
                OperatorDeliveryDestination(
                    "console", InteractionChannel.CONSOLE, "local plain-text console"
                ), message_channel,
            ))
        if sms_service is not None:
            routes.append(OperatorDeliveryRoute(
                OperatorDeliveryDestination(
                    "sms", InteractionChannel.REMOTE_TEXT, "configured operator SMS"
                ), sms_service,
            ))
        delivery_routes = OperatorDeliveryRouteCatalog(routes)
        # Preserve embedded-console routing and the existing headless SMS default.
        # The local endpoint and its attachment state never displace that selection.
        notification_sink = message_channel if args.console else (sms_service or message_channel)
        persistent_memory = build_persistent_memory_store(args)
        if persistent_memory is not None:
            composition_cleanup.callback(persistent_memory.close)
        conversation_history = build_conversation_history_store(args)
        if conversation_history is not None:
            composition_cleanup.callback(conversation_history.close)
        jobs = build_job_store(args)
        if jobs is not None:
            composition_cleanup.callback(jobs.close)
        job_workspaces = build_job_workspace_store(args)
        if job_workspaces is not None:
            composition_cleanup.callback(job_workspaces.close)
        resources = ResourceArbiter()
        application = RobotApplication(
            profile, hardware, ApplicationOptions(startup_prompt=args.startup_prompt,
                                                  launch_identity=getattr(args, "launch_identity", None),
                                                  initiative_enabled=args.initiative,
                                                  initiative_platform_attention_enabled=args.initiative_platform_attention,
                                                  initiative_actions_enabled=args.initiative_actions,
                                                  initiative_messages_enabled=args.initiative_messages,
                                                  initiative_continuation_enabled=args.initiative_continuation,
                                                  initiative_goal_closure_enabled=args.initiative_goal_closure,
                                                  jobs_auto_continue=args.jobs_auto_continue,
                                                  review_operator_goals=args.review_operator_goals,
                                                  jobs_heartbeat_seconds=args.jobs_heartbeat_seconds,
                                                  jobs_max_auto_steps=args.jobs_max_auto_steps,
                                                  simulation_daily=args.simulation_daily,
                                                  daily_usd=args.daily_usd,
                                                  jobs_max_concurrent_work=args.jobs_max_concurrent_work,
                                                  jobs_scheduler_poll_seconds=args.jobs_scheduler_poll_seconds,
                                                  shared_reads_enabled=args.shared_reads_enabled,
                                                  findings_context_selection_enabled=args.findings_context_selection_enabled,
                                                  voice_enabled=args.voice_enabled,
                                                  voice_wake_word_enabled=args.voice_wake_word_enabled,
                                                  voice_tts_mode=args.tts,
                                                  cognition_backend=args.cognition,
                                                  camera_backend=args.camera,
                                                  diagnostics_enabled=True,
                                                  runtime_mode=("diagnostics" if args.diagnostics
                                                                else "console" if args.console
                                                                else "run")),
            body_backend=(VirtualBodyBackend()
                          if isinstance(hardware, VirtualHardwareBackend) else None),
            reflexes=(PresenceCenteringReflex(),),
            camera_backend=camera,
            cognition_backend=cognition,
            visual_perception_backend=vision,
            operator_message_sink=notification_sink,
            operator_delivery_routes=delivery_routes,
            platform_monitor_policy=build_platform_monitor_policy(args),
            power_monitor_policy=PowerMonitorPolicy(
                interval_seconds=args.power_interval_seconds,
                attention_voltage_v=args.power_attention_voltage_v,
                recovery_voltage_v=args.power_recovery_voltage_v,
            ),
            voice_provider=(FusionHatVoiceProvider()
                            if args.voice_enabled
                            and isinstance(hardware, FusionHatHardwareBackend) else None),
            text_to_speech_provider=build_text_to_speech_provider(
                args, hardware, observability
            ),
            voice_policy=VoiceSessionPolicy(args.voice_initial_timeout_seconds, args.voice_followup_timeout_seconds),
            voice_wake_words=(args.voice_wake_words
                              if args.voice_enabled and args.voice_wake_word_enabled
                              and isinstance(hardware, FusionHatHardwareBackend) else None),
            timezone_name=args.timezone,
            persistent_memory_store=persistent_memory,
            conversation_history_store=conversation_history,
            conversation_media_store=media_store,
            image_limits=args.vision_configuration.image_limits,
            operator_limits=getattr(args, "operator_limits", OperatorLimits()),
            conversation_session_id=(
                history_evidence.current_run_id
                if history_evidence is not None else None
            ),
            job_store=jobs,
            job_workspace_store=job_workspaces,
            run_history_evidence=history_evidence,
            observability=observability,
            interaction_environment=InteractionEnvironment(args.interaction_environment),
            sms_service=sms_service,
            resource_arbiter=resources,
            earcon_player=EarconPlayer(
                resources,
                FusionHatEarconOutput()
                if args.earcons_enabled
                and isinstance(hardware, FusionHatHardwareBackend) else None,
            ),
        )
        composition_cleanup.pop_all()
    if args.diagnostics:
        try:
            await application.start()
            application.refresh_platform_state()
            print(format_summary(application.summary()))
            assert application.runtime_state.platform is not None
            print(format_platform(application.runtime_state.platform))
            if isinstance(hardware, FusionHatHardwareBackend):
                print(
                    f"[FUSION] driver=ready pwm_channels={len(hardware.pwm_channels)} "
                    "status=ready"
                )
                if args.fusion_servo_test is not None:
                    print(run_fusion_servo_test(hardware, args.fusion_servo_test))
                if args.fusion_battery_test:
                    print(run_fusion_battery_test(hardware))
            if args.camera_test is not None:
                frame = application.capture_camera_frame()
                args.camera_test.write_bytes(frame.data)
                assert camera is not None
                print(
                    f"[CAMERA] backend={camera.identifier} width={frame.width} "
                    f"height={frame.height} media_type={frame.media_type} "
                    f"bytes={len(frame.data)} output={args.camera_test} status=ok"
                )
        finally:
            if cleanup_started is not None:
                cleanup_started.set()
            await application.stop()
        return 0

    local_console = LocalConsoleServer(
        RuntimeConsole(application, history_root=history_root, process_owning=args.console), message_channel,
        directory=args.local_console_directory, legacy=args.console,
    ) if args.local_console_enabled else None
    if args.console:
        return await _run_console_application(
            application, terminal or AsyncLineTerminal(no_color=args.no_color), message_channel,
            history_root,
            cleanup_started=cleanup_started,
            local_console=local_console,
        )

    return await _run_headless_application(application, shutdown_requested, local_console=local_console)


async def _run_headless_application(
    application: RobotApplication,
    shutdown_requested: asyncio.Event | None = None,
    *, local_console: LocalConsoleServer | None = None,
) -> int:
    """Run one headless application, including the daemon shutdown race."""
    async def run():
        if local_console is None:
            await application.run()
            return
        try:
            await application.start()
            await local_console.start()
            await application.wait_for_stop()
        finally:
            try:
                await local_console.close()
            finally:
                await application.stop()

    if shutdown_requested is None:
        await run()
        return 0
    run_task = asyncio.create_task(run(), name="application-run")
    signal_task = asyncio.create_task(shutdown_requested.wait(), name="sigterm-wait")
    try:
        done, _ = await asyncio.wait(
            (run_task, signal_task), return_when=asyncio.FIRST_COMPLETED,
        )
        cancelled_for_shutdown = signal_task in done and not run_task.done()
        if cancelled_for_shutdown:
            application.request_stop()
            if application.state in (LifecycleState.CREATED, LifecycleState.STARTING):
                # Wake blocked startup; application.run still owns partial cleanup.
                run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            if not cancelled_for_shutdown or asyncio.current_task().cancelling():
                raise
        return 0
    finally:
        for task in (run_task, signal_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(run_task, signal_task, return_exceptions=True)


async def _run_process_application(
    args: argparse.Namespace, profile: RobotProfile, history_root: Path,
    history_evidence: RunHistoryEvidenceReader, observability: RunObservability,
) -> int:
    """Own SIGINT/SIGTERM through startup, execution, and lifecycle cleanup."""
    loop = asyncio.get_running_loop()
    shutdown_requested = asyncio.Event()
    cleanup_started = asyncio.Event()
    enabled = getattr(args, "ctrl_c_shutdown_enabled", args.mode != "console")
    terminal = None

    def request_shutdown(signum: signal.Signals) -> None:
        if shutdown_requested.is_set():
            return
        LOGGER.info("[PROCESS] signal=%s action=shutdown_requested", signum.name)
        shutdown_requested.set()

    def interrupt() -> None:
        if enabled:
            request_shutdown(signal.SIGINT)
        elif terminal is not None:
            terminal.cancel_input()

    if args.mode == "console":
        terminal = AsyncLineTerminal(
            no_color=getattr(args, "no_color", False), on_interrupt=interrupt,
        )
    previous = {}
    work = waiter = None
    try:
        for signum, callback in ((signal.SIGINT, interrupt),
                                 (signal.SIGTERM, lambda: request_shutdown(signal.SIGTERM))):
            old = signal.getsignal(signum)
            # asyncio has no public getter for registered loop callbacks. Keep
            # the Unix selector Handle too, as prompt_toolkit does for SIGWINCH.
            old_loop_handler = getattr(loop, "_signal_handlers", {}).get(signum)
            loop.add_signal_handler(signum, callback)
            previous[signum] = (old, old_loop_handler)
        work = asyncio.create_task(_run_application(
            args, profile, history_root, history_evidence, observability,
            shutdown_requested, terminal, cleanup_started,
        ), name="runtime-application")
        waiter = asyncio.create_task(shutdown_requested.wait(), name="process-shutdown")
        done, _ = await asyncio.wait((work, waiter), return_when=asyncio.FIRST_COMPLETED)
        if work in done or args.mode == "run" or cleanup_started.is_set():
            # Headless lifecycle requests stop itself, including partial start.
            # Console/diagnostics mark cleanup before awaiting stop: a late
            # signal must join that cleanup rather than cancel it. Caller task
            # cancellation still propagates through the ordinary await.
            return await work
        # Console/diagnostics cancellation wakes blocked startup or commands;
        # their existing finally blocks still own application.stop(). Only this
        # explicit signal cancellation is consumed here, never caller cancellation.
        work.cancel()
        try:
            return await work
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return 0
    finally:
        tasks = [task for task in (work, waiter) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for signum, (old, old_loop_handler) in previous.items():
                loop.remove_signal_handler(signum)
                if old_loop_handler is not None:
                    loop.add_signal_handler(signum, old_loop_handler._callback,
                                            *old_loop_handler._args)
                else:
                    signal.signal(signum, old)


def main(
    argv: Sequence[str] | None = None,
    *,
    history_root: Path = DEFAULT_HISTORY_ROOT,
    deployment: dict | None = None,
) -> int:
    parser, args, _ = parse_launch_arguments(argv)
    args.launch_identity = LaunchIdentity.capture(deployment or {}, args.instruction_digests)
    try:
        validate_launch_dependencies(args)
    except ConfigurationError as error:
        parser.error(str(error))
    try:
        profile = load_profile(args.profile, args.profiles_directory)
        if args.state_directory is not None:
            history_root = args.state_directory.resolve() / "runs"
    except ProfileLoadError as error:
        parser.error(str(error))

    history: RunHistory | None = None
    try:
        history = start_run(
            history_root,
            profile=args.profile,
            hardware=args.hardware,
            config_source=str(args.config) if args.config is not None else None,
        )
    except OSError as error:
        configure_logging(no_color=args.no_color)
        cleanup = (
            "complete" if error.cleanup_complete else "incomplete"
        ) if isinstance(error, RunHistorySetupError) else "not_needed"
        LOGGER.warning(
            "[RUN] history=%s status=unavailable provisional_cleanup=%s",
            history_root,
            cleanup,
        )
    else:
        if not configure_logging(
            no_color=args.no_color, history_log=history.log_path,
        ):
            cleanup_complete = history.abort()
            LOGGER.warning(
                "[RUN] history=%s status=unavailable provisional_cleanup=%s",
                history.directory,
                "complete" if cleanup_complete else "incomplete",
            )
            history = None
        else:
            LOGGER.info(
                "[RUN] id=%s history=%s status=started",
                history.run_id,
                history.directory,
            )
            history.mark_started()
    if args.config is not None:
        LOGGER.info("[CONFIG] source=%s status=loaded", args.config)

    observability = RunObservability(
        history.run_id if history is not None else None,
        pricing=BUILT_IN_PRICING,
        ledger=Ledger.open(
            history_root, agent=profile.identifier, session=history.run_id,
            timezone=args.timezone, jobs_path=args.jobs_database_path,
        ) if history is not None else None,
    )
    LOGGER.info("[OBS] status=ready")
    try:
        result = _run_with_asyncio_cleanup(
            _run_process_application(
                args, profile, history_root,
                RunHistoryEvidenceReader(history_root, history.run_id,
                                         timezone_name=args.timezone)
                if history is not None else RunHistoryEvidenceReader(
                    history_root, timezone_name=args.timezone), observability,
            )
        )
    except (
        FusionHatUnavailableError, Picamera2UnavailableError,
        PiperTTSUnavailableError,
        OpenAITTSUnavailableError,
        ElevenLabsTTSUnavailableError,
        ConsoleConnectionError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        result = 2
    except KeyboardInterrupt:
        result = 130
    finally:
        if observability.ledger is not None:
            observability.ledger.close()
    if history is not None:
        try:
            status = history.finalize(result)
        except OSError:
            LOGGER.warning(
                "[RUN] id=%s history=%s status=finalization_unavailable",
                history.run_id,
                history.directory,
            )
        else:
            LOGGER.info(
                "[RUN] id=%s status=%s exit_code=%s",
                history.run_id,
                status,
                result,
            )
    status = "completed" if result == 0 else "interrupted" if result == 130 else "failed"
    shutdown = "normal" if result == 0 else "interrupted" if result == 130 else "failed"
    if result == 130:
        observability.increment("interruptions")
    summary = observability.finalize(
        status, shutdown=shutdown,
        directory=history.directory if history is not None else None,
    )
    persistence, persistence_error = observability.summary_persistence
    if persistence == "written" and history is not None:
        LOGGER.info("[OBS] summary_written run=%s path=%s", history.run_id,
                    history.directory / "summary.json")
    elif persistence == "failed" and history is not None:
        LOGGER.warning("[OBS] summary_write_failed run=%s path=%s error=%s",
                       history.run_id, history.directory / "summary.json",
                       persistence_error)
    LOGGER.info("\n%s", observability.banner(summary))
    LOGGER.info("[PROCESS] main status=returning exit_code=%s", result)
    return result


def validate_launch_dependencies(args: argparse.Namespace) -> None:
    """Validate pure cross-field launch rules without constructing runtime adapters."""
    from embodied_runtime.config import OpenAICompatibleConfig
    validate_cognition_configuration(
        args.cognition, getattr(args, "cognition_model", None),
        getattr(args, "cognition_openai_compatible", OpenAICompatibleConfig()),
    )
    if args.local_console_directory is not None and (
        not args.local_console_directory.is_absolute() or '..' in args.local_console_directory.parts
    ):
        raise ConfigurationError('--local-console-directory must be absolute without ..')
    if args.initiative_platform_attention and not args.initiative:
        raise ConfigurationError("--initiative-platform-attention requires --initiative")
    if args.initiative_goal_closure and not args.initiative:
        raise ConfigurationError("--initiative-goal-closure requires --initiative")
    if args.initiative_actions and not args.initiative:
        raise ConfigurationError("--initiative-actions requires --initiative")
    if args.initiative_messages and not args.initiative:
        raise ConfigurationError("--initiative-messages requires --initiative")
    if args.initiative_messages and not (args.console or args.local_console_enabled or args.sms_enabled):
        raise ConfigurationError(
            "--initiative-messages requires a configured operator delivery route "
            "(enabled local console, --console, or enabled SMS)"
        )
    if args.initiative_continuation and not args.initiative:
        raise ConfigurationError("--initiative-continuation requires --initiative")
    if (args.initiative_continuation and
            not (args.initiative_actions or args.initiative_messages)):
        raise ConfigurationError(
            "--initiative-continuation requires --initiative-actions or "
            "--initiative-messages"
        )
    if args.initiative and args.cognition == "none":
        raise ConfigurationError("--initiative requires a cognition backend")
    if args.vision != "none" and args.cognition == "none":
        raise ConfigurationError("--vision requires a cognition backend")
    if args.tts == "piper" and not args.piper_model:
        raise ConfigurationError("Piper TTS requires voice.piper_model or --piper-model")
    if args.tts == "elevenlabs" and not (
        args.elevenlabs_tts_voice_id and args.elevenlabs_tts_voice_id.strip()
    ):
        raise ConfigurationError(
            "ElevenLabs TTS requires voice.elevenlabs_tts_voice_id or "
            "--elevenlabs-tts-voice-id"
        )
    if args.tts == "espeak" and args.fallback_tts == "espeak":
        raise ConfigurationError("--fallback-tts espeak cannot equal primary espeak")
    if args.fusion_servo_test is not None and not args.diagnostics:
        raise ConfigurationError("--fusion-servo-test requires --diagnostics")
    if args.fusion_servo_test is not None and args.hardware != "fusion-hat":
        raise ConfigurationError("--fusion-servo-test requires --hardware fusion-hat")
    if args.fusion_battery_test and not args.diagnostics:
        raise ConfigurationError("--fusion-battery-test requires --diagnostics")
    if args.fusion_battery_test and args.hardware != "fusion-hat":
        raise ConfigurationError("--fusion-battery-test requires --hardware fusion-hat")
    if args.camera_test is not None and not args.diagnostics:
        raise ConfigurationError("--camera-test requires --diagnostics")
    if args.camera_test is not None and args.camera == "none":
        raise ConfigurationError("--camera-test requires a selected camera")
