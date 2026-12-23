"""Bounded deliberative attention and autonomous transition selection."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace as dataclass_replace
import logging
from time import monotonic
from typing import Literal

from embodied_runtime.cognition.outcome import (
    InitiativeAcquisitionOutcome, InitiativeEffectOutcome,
)

from embodied_runtime.events import (
    BodyOrientationChanged, Event, EventBus, Subscription,
    ThermalWarningCleared, ThermalWarningRaised, TemporalFollowupDue,
)
from embodied_runtime.observations import (
    SemanticObservation, SemanticObservationFact,
    observation_from_body_orientation, observation_from_platform_transition,
    observation_from_temporal_followup,
)
from embodied_runtime.observability import RunObservability

LOGGER = logging.getLogger(__name__)

INITIATIVE_REQUEST = (
    "Assess the attention stimulus against your current active goal. "
    "Briefly explain whether the current robot state appears relevant to that goal. "
    "This is a read-only attention pass; do not claim to have taken action."
)
ACTION_INITIATIVE_REQUEST = (
    "Assess the attention stimulus against your current active goal. "
    "If one available semantic capability is appropriate and necessary, you may "
    "request at most one. Available capabilities are permissions, not obligations. "
    "If you address the operator, do not assume they will reply and do not wait for "
    "a response. "
    "Do not set, replace, resolve, or reinterpret the active goal."
)
CONTINUATION_INITIATIVE_REQUEST = (
    "Review the first autonomous effect and fresh current Runtime context against "
    "the SAME active goal. The first effect and its runtime-produced result are "
    "authoritative. If one remaining DISTINCT semantic capability is still necessary, "
    "you may request at most one; you are not required to act. Do not repeat the first "
    "capability or retry a rejected operation. Do not create, replace, reinterpret, "
    "resolve, or cancel goals. Do not assume another continuation will occur. After "
    "this request, autonomous semantic execution stops. Available capabilities are "
    "permissions, not obligations."
)
MAX_DIAGNOSTIC_RESPONSE_CHARS = 2000
MAX_AUTONOMOUS_ACQUISITIONS_PER_EPISODE = 2

EpisodeState = Literal["created", "active", "closed"]
EpisodeCompletionReason = Literal["handled", "no_action", "error", "cancelled", "stale_goal"]
AttentionLane = Literal["operator", "autonomous"]


@dataclass(frozen=True, slots=True)
class AttentionEpisode:
    """Identity, focus, binding, and lifecycle for one bounded deliberation."""

    id: int
    trigger_kind: str
    trigger_source: str
    concern: str
    goal_id: int | None
    lane: AttentionLane
    state: EpisodeState = "created"
    completion_reason: EpisodeCompletionReason | None = None
    started_monotonic: float | None = None

    def render(self) -> str:
        goal = "none" if self.goal_id is None else f"G{self.goal_id}"
        return "\n".join((
            "Attention episode",
            "These values are runtime-owned and fixed for this bounded episode.",
            f"  id: E{self.id}",
            f"  lane: {self.lane}",
            f"  concern: {self.concern}",
            f"  goal_id: {goal}",
            "The episode ends after the currently authorized bounded execution path.",
        ))


class AttentionEpisodeCoordinator:
    """Own globally unique operator, general-autonomy, and bounded Job episodes."""

    def __init__(self, monotonic_clock: Callable[[], float] = monotonic,
                 observability: RunObservability | None = None,
                 max_concurrent_job_episodes: int = 1) -> None:
        if not 1 <= max_concurrent_job_episodes <= 256:
            raise ValueError("max_concurrent_job_episodes must be from 1 to 256")
        self._next_id = 1
        self._current: dict[AttentionLane, AttentionEpisode | None] = {
            "operator": None,
            "autonomous": None,
        }
        self._last: AttentionEpisode | None = None
        self._job_episodes: dict[int, AttentionEpisode] = {}
        self._max_concurrent_job_episodes = max_concurrent_job_episodes
        self._last_completed_monotonic: float | None = None
        self._monotonic = monotonic_clock
        self._operator_waiters = 0
        self._condition = asyncio.Condition()
        self._observability = observability

    @property
    def current_operator(self) -> AttentionEpisode | None:
        return self._current["operator"]

    @property
    def current_autonomous(self) -> AttentionEpisode | None:
        episodes = self.current_autonomous_episodes
        return episodes[0] if len(episodes) == 1 else None

    @property
    def current_autonomous_episodes(self) -> tuple[AttentionEpisode, ...]:
        general = self._current["autonomous"]
        return (() if general is None else (general,)) + tuple(
            self._job_episodes.values()
        )

    @property
    def general_autonomous_active(self) -> bool:
        return self._current["autonomous"] is not None

    def current_for_lane(self, lane: AttentionLane) -> AttentionEpisode | None:
        return self._current[lane]

    @property
    def any_active(self) -> bool:
        return self.current_operator is not None or bool(self.current_autonomous_episodes)

    @property
    def last(self) -> AttentionEpisode | None:
        return self._last

    @property
    def last_completed_monotonic(self) -> float | None:
        return self._last_completed_monotonic

    @property
    def operator_waiting(self) -> bool:
        return self._operator_waiters > 0

    def try_start(self, trigger_kind: str, trigger_source: str, concern: str,
                  goal_id: int | None) -> AttentionEpisode | None:
        """Start autonomous work only when idle and no operator is waiting."""
        if (self.current_autonomous_episodes or self.current_operator is not None
                or self._operator_waiters):
            return None
        return self._start("autonomous", trigger_kind, trigger_source, concern, goal_id)

    def try_start_job(self, trigger_source: str, concern: str,
                      goal_id: int) -> AttentionEpisode | None:
        """Claim one bounded Job episode without broadening general autonomy."""
        if (self._current["autonomous"] is not None
                or self.current_operator is not None or self._operator_waiters
                or len(self._job_episodes) >= self._max_concurrent_job_episodes):
            return None
        episode = self._start(
            "autonomous", "job_run", trigger_source, concern, goal_id,
            install_current=False,
        )
        self._job_episodes[episode.id] = episode
        return episode

    async def start_operator(self, trigger_source: str, concern: str) -> AttentionEpisode:
        """Wait fairly enough to serialize an explicit operator request."""
        async with self._condition:
            self._operator_waiters += 1
            try:
                await self._condition.wait_for(lambda: self.current_operator is None)
                return self._start(
                    "operator", "operator_utterance", trigger_source, concern, None
                )
            finally:
                self._operator_waiters -= 1

    def _start(self, lane: AttentionLane, trigger_kind: str, trigger_source: str, concern: str,
               goal_id: int | None, *, install_current: bool = True) -> AttentionEpisode:
        episode = AttentionEpisode(
            self._next_id, trigger_kind, trigger_source, concern, goal_id, lane,
            state="active", started_monotonic=self._monotonic(),
        )
        self._next_id += 1
        if install_current:
            self._current[lane] = episode
        goal = "none" if goal_id is None else f"G{goal_id}"
        LOGGER.info("[ATTENTION] episode=E%s lane=%s status=started trigger=%s source=%s goal=%s",
                    episode.id, lane, trigger_kind, trigger_source, goal)
        if self._observability is not None:
            self._observability.increment(
                "attention_episodes_started",
                dimension=("attention_sources", trigger_source),
            )
            self._observability.increment(
                "operator_attention_episodes" if trigger_kind == "operator_utterance"
                else "automatic_attention_episodes"
            )
            self._observability.event("attention", "episode", "started",
                source=trigger_source,
                identifiers={"episode_id": episode.id, **(
                    {} if goal_id is None else {"goal_id": goal_id})},
                metadata={"trigger": trigger_kind, "lane": lane})
        return episode

    def close(self, episode: AttentionEpisode,
              reason: EpisodeCompletionReason) -> AttentionEpisode:
        is_job = self._job_episodes.get(episode.id) is episode
        if self._current[episode.lane] is not episode and not is_job:
            return dataclass_replace(episode, state="closed", completion_reason=reason)
        closed = dataclass_replace(episode, state="closed", completion_reason=reason)
        if is_job:
            self._job_episodes.pop(episode.id, None)
        else:
            self._current[episode.lane] = None
        self._last = closed
        self._last_completed_monotonic = self._monotonic()
        goal = "none" if episode.goal_id is None else f"G{episode.goal_id}"
        LOGGER.info("[ATTENTION] episode=E%s lane=%s status=closed reason=%s goal=%s",
                    episode.id, episode.lane, reason, goal)
        if self._observability is not None:
            self._observability.increment(
                "attention_episodes_completed",
                dimension=("attention_completion_reasons", reason),
            )
            self._observability.event("attention", "episode", "closed",
                source=episode.trigger_source,
                identifiers={"episode_id": episode.id, **(
                    {} if episode.goal_id is None else {"goal_id": episode.goal_id})},
                metadata={"reason": reason, "lane": episode.lane})
        # close() is synchronous so autonomous completion callbacks cannot race it;
        # wake explicit waiters on the next loop turn.
        asyncio.get_running_loop().create_task(self._notify_idle())
        return closed

    async def _notify_idle(self) -> None:
        async with self._condition:
            self._condition.notify_all()


def concern_for_stimulus(stimulus: "AttentionStimulus") -> str:
    """Derive the episode's immutable concern without cognition."""
    labels = {
        "body_orientation_changed": "Assess reflex body-orientation transition against active goal",
        "memory_pressure_raised": "Assess memory-pressure transition against active goal",
        "memory_pressure_cleared": "Assess memory-pressure transition against active goal",
        "thermal_warning_raised": "Assess thermal-warning transition against active goal",
        "thermal_warning_cleared": "Assess thermal-warning transition against active goal",
        "temporal_followup_due": "Re-evaluate due temporal follow-up against active goal",
    }
    return labels.get(stimulus.kind, f"Assess {stimulus.kind} transition against active goal")


@dataclass(frozen=True, slots=True, init=False)
class AttentionStimulus:
    observation: SemanticObservation

    def __init__(self, observation: SemanticObservation | str, *legacy: object) -> None:
        """Wrap an observation; temporarily accept the Phase 6 positional shape."""
        if isinstance(observation, SemanticObservation):
            if legacy:
                raise TypeError("unexpected arguments with SemanticObservation")
            value = observation
        else:
            if len(legacy) != 5:
                raise TypeError("legacy AttentionStimulus requires six arguments")
            source, previous_yaw, previous_pitch, yaw, pitch = legacy
            value = SemanticObservation(observation, str(source), (
                SemanticObservationFact("previous_yaw_deg", str(previous_yaw)),
                SemanticObservationFact("previous_pitch_deg", str(previous_pitch)),
                SemanticObservationFact("yaw_deg", str(yaw)),
                SemanticObservationFact("pitch_deg", str(pitch)),
            ))
        object.__setattr__(self, "observation", value)

    @property
    def kind(self) -> str:
        return self.observation.kind

    @property
    def source(self) -> str:
        return self.observation.source

    def render(self, *, actions_enabled: bool | None = False) -> str:
        capability_guidance = (
            (
                "Available tools are permissions, not obligations. Do not claim an action "
                "succeeded until its runtime-produced tool result says so."
            )
            if actions_enabled else
            (
                "No semantic tools or actions are available in this pass. Do not claim an "
                "action occurred unless Runtime context says it did."
            )
        )
        lines = [
            "Attention stimulus",
            "This is a runtime-generated reason for an unsolicited cognition",
            "pass. It is not operator input. Runtime context is authoritative for current",
            "facts; Active goal is authoritative for current intention; Working memory is",
            "historical and may be stale.",
        ]
        if actions_enabled is not None:
            lines.append(capability_guidance)
        lines.extend((
            "",
            "Semantic observation:",
            f"  kind: {self.kind}",
            f"  source: {self.source}",
        ))
        if self.observation.occurred_at_ns is not None:
            lines.append(f"  occurred_at_monotonic_ns: {self.observation.occurred_at_ns}")
        lines.extend(f"  {fact.name}: {fact.value}" for fact in self.observation.facts)
        if self.kind == "temporal_followup_due":
            lines.extend((
                "",
                "A previously requested one-shot temporal follow-up is now due.",
                "The scheduling request did not reserve future authority.",
                "Re-evaluate its purpose against fresh Runtime context and the SAME active goal.",
                "Use only currently available bounded capabilities if needed.",
            ))
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class InitiativeContinuationStimulus:
    """Provider-neutral facts grounding the sole continuation decision."""

    first_effect_name: str
    first_effect_status: str
    first_effect_result: str
    attention_kind: str
    attention_source: str
    acquisitions: tuple[InitiativeAcquisitionOutcome, ...] = ()

    def render(self) -> str:
        lines = [
            "Initiative continuation stimulus",
            "The first effect already occurred; this runtime-produced result is authoritative.",
            f"  first_effect_name: {self.first_effect_name}",
            f"  first_effect_status: {self.first_effect_status}",
            f"  first_effect_result: {self.first_effect_result}",
            f"  attention_kind: {self.attention_kind}",
            f"  attention_source: {self.attention_source}",
        ]
        if self.acquisitions:
            lines.append("Prior ordered acquisition evidence:")
            for index, acquisition in enumerate(self.acquisitions, start=1):
                lines.extend(acquisition.render(index))
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class AcquisitionFollowupStimulus:
    """Ground a bounded follow-up, including optional Job verification."""

    acquisitions: tuple[InitiativeAcquisitionOutcome, ...]

    verification: bool = False

    def render(self) -> str:
        used = len(self.acquisitions)
        limit = MAX_AUTONOMOUS_ACQUISITIONS_PER_EPISODE + int(self.verification)
        if not (2 if self.verification else 1) <= used <= limit:
            raise ValueError("invalid acquisition follow-up count")
        remaining = limit - used
        lines = [
            "Autonomous acquisition follow-up stimulus",
            f"  acquisitions_used: {used}",
            f"  acquisitions_remaining: {remaining}",
            "Current Runtime context was freshly reconstructed for this request.",
            "Ordered acquisition evidence follows; rejected attempts still consumed a slot.",
        ]
        for index, acquisition in enumerate(self.acquisitions, start=1):
            lines.extend(acquisition.render(index))
        if self.verification:
            lines.append(
                "One optional verification read remains. Use it only to resolve a material "
                "uncertainty or check a historical claim. Otherwise finish now. Choose at "
                "most one offered capability. No read follows an effect."
                if remaining else "Verification spent. No further reads. Choose at most one "
                "available effect or finish."
            )
        elif remaining:
            lines.extend((
                "You may request one more read-only acquisition only when materially "
                "necessary for the SAME episode concern and SAME active goal.",
                "Do not retry or request the same information again merely because a tool "
                "is available; stop gathering once enough evidence exists.",
                "Alternatively request at most one semantic effect, or do nothing. There "
                "will be no more standard reads. Use only what is offered at each decision.",
            ))
        else:
            lines.extend((
                "Both acquisition opportunities are consumed. No further read-only "
                "acquisition is available.",
                "Request at most one available semantic effect, or do nothing.",
            ))
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class AttentionStatus:
    enabled: bool
    state: str
    last_trigger: str | None
    last_source: str | None
    last_response: str | None
    last_action: str | None
    last_action_status: str | None
    last_continuation_state: str
    last_continuation_action: str | None
    last_continuation_action_status: str | None
    last_continuation_response: str | None
    last_outcome_state: str
    last_goal_closure: str
    last_outcome_response: str | None
    last_inspection_state: str
    last_inspection_area: str | None
    last_inspection_status: str | None
    last_visual_state: str
    last_visual_focus: str | None
    last_visual_status: str | None
    operator_episode_id: int | None
    operator_episode_state: str | None
    operator_episode_concern: str | None
    operator_episode_goal_id: int | None
    operator_episode_trigger: str | None
    operator_episode_source: str | None
    autonomous_episode_id: int | None
    autonomous_episode_state: str | None
    autonomous_episode_concern: str | None
    autonomous_episode_goal_id: int | None
    autonomous_episode_trigger: str | None
    autonomous_episode_source: str | None
    last_episode_id: int | None
    last_episode_state: str | None
    last_episode_concern: str | None
    last_episode_goal_id: int | None
    last_episode_trigger: str | None
    last_episode_source: str | None
    last_episode_completion_reason: str | None


@dataclass(frozen=True, slots=True)
class InitiativeOutcome:
    response: str
    action: str | None = None
    action_status: str | None = None
    acquisitions: tuple[InitiativeAcquisitionOutcome, ...] = ()
    effects: tuple[InitiativeEffectOutcome, ...] = ()


class GoalAttentionController:
    """Select a relevant transition and own one initiative task's diagnostics."""

    def __init__(self, *, enabled: bool, platform_attention_enabled: bool = False,
                 backend_available: bool,
                 is_running: Callable[[], bool], has_active_goal: Callable[[], bool],
                 current_goal: Callable[[], object | None],
                 claim_temporal_due: Callable[..., TemporalFollowupDue | None],
                 coordinator: AttentionEpisodeCoordinator | None = None,
                 routine_block: Callable[[], str | None] = lambda: None,
                 run_initiative: Callable[[AttentionStimulus, AttentionEpisode], Awaitable[InitiativeOutcome]]) -> None:
        self.enabled = enabled
        self.platform_attention_enabled = platform_attention_enabled
        self._backend_available = backend_available
        self._is_running = is_running
        self._has_active_goal = has_active_goal
        self._current_goal = current_goal
        self._claim_temporal_due = claim_temporal_due
        self._routine_block = routine_block
        self._run_initiative = run_initiative
        self._subscriptions: list[Subscription[Event]] = []
        self._task: asyncio.Task[None] | None = None
        self.coordinator = coordinator or AttentionEpisodeCoordinator()
        self._state = "idle" if enabled else "disabled"
        self._last_trigger: str | None = None
        self._last_source: str | None = None
        self._last_response: str | None = None
        self._last_action: str | None = None
        self._last_action_status: str | None = None
        self._last_continuation_state = "not_run"
        self._last_continuation_action: str | None = None
        self._last_continuation_action_status: str | None = None
        self._last_continuation_response: str | None = None
        self._last_outcome_state = "not_run"
        self._last_goal_closure = "none"
        self._last_outcome_response: str | None = None
        self._last_inspection_state = "not_run"
        self._last_inspection_area: str | None = None
        self._last_inspection_status: str | None = None
        self._last_visual_state = "not_run"
        self._last_visual_focus: str | None = None
        self._last_visual_status: str | None = None

    async def start(self, events: EventBus) -> None:
        if not self.enabled:
            return
        if self._subscriptions:
            raise RuntimeError("Attention controller is already started")
        self._subscriptions.append(events.subscribe(BodyOrientationChanged, self._on_body_event))
        self._subscriptions.append(events.subscribe(
            TemporalFollowupDue, self._on_temporal_event
        ))
        if self.platform_attention_enabled:
            for event_type in (ThermalWarningRaised, ThermalWarningCleared):
                self._subscriptions.append(events.subscribe(event_type, self._on_platform_event))
        LOGGER.info("[ATTENTION] policy=goal_semantic_transitions platform=%s status=ready",
                    "enabled" if self.platform_attention_enabled else "disabled")

    async def stop(self) -> None:
        subscriptions, self._subscriptions = tuple(self._subscriptions), []
        for subscription in subscriptions:
            await subscription.close()
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self.enabled and self._state == "in_flight":
            self._state = "idle"

    def status(self) -> AttentionStatus:
        operator = self.coordinator.current_operator
        autonomous = self.coordinator.current_autonomous
        return AttentionStatus(self.enabled, self._state, self._last_trigger,
                               self._last_source, self._last_response,
                               self._last_action, self._last_action_status,
                               self._last_continuation_state,
                               self._last_continuation_action,
                               self._last_continuation_action_status,
                               self._last_continuation_response,
                               self._last_outcome_state, self._last_goal_closure,
                               self._last_outcome_response,
                               self._last_inspection_state, self._last_inspection_area,
                               self._last_inspection_status,
                               self._last_visual_state, self._last_visual_focus,
                               self._last_visual_status,
                               operator.id if operator else None,
                               operator.state if operator else None,
                               operator.concern if operator else None,
                               operator.goal_id if operator else None,
                               operator.trigger_kind if operator else None,
                               operator.trigger_source if operator else None,
                               autonomous.id if autonomous else None,
                               autonomous.state if autonomous else None,
                               autonomous.concern if autonomous else None,
                               autonomous.goal_id if autonomous else None,
                               autonomous.trigger_kind if autonomous else None,
                               autonomous.trigger_source if autonomous else None,
                               self.coordinator.last.id if self.coordinator.last else None,
                               self.coordinator.last.state if self.coordinator.last else None,
                               self.coordinator.last.concern if self.coordinator.last else None,
                               self.coordinator.last.goal_id if self.coordinator.last else None,
                               self.coordinator.last.trigger_kind if self.coordinator.last else None,
                               self.coordinator.last.trigger_source if self.coordinator.last else None,
                               self.coordinator.last.completion_reason if self.coordinator.last else None)

    def record_visual(self, *, state: str | None = None,
                      focus: str | None = None, status: str | None = None) -> None:
        if state is not None:
            self._last_visual_state = state
        if focus is not None:
            self._last_visual_focus = focus[:300]
        if status is not None:
            self._last_visual_status = status

    def record_inspection(self, *, state: str | None = None,
                          area: str | None = None, status: str | None = None) -> None:
        if state is not None:
            self._last_inspection_state = state
        if area is not None:
            self._last_inspection_area = area
        if status is not None:
            self._last_inspection_status = status

    def record_action(self, action: str, status: str) -> None:
        """Record the latest runtime-produced result for the in-flight episode."""
        self._last_action = action
        self._last_action_status = status

    def record_outcome(
        self, *, state: str | None = None, closure: str | None = None,
        response: str | None = None,
    ) -> None:
        """Update volatile outcome diagnostics without interpreting goal semantics."""
        if state is not None:
            self._last_outcome_state = state
        if closure is not None:
            self._last_goal_closure = closure
        if response is not None:
            self._last_outcome_response = response[:MAX_DIAGNOSTIC_RESPONSE_CHARS]

    def record_continuation(
        self, *, state: str | None = None, action: str | None = None,
        action_status: str | None = None, response: str | None = None,
    ) -> None:
        """Update volatile continuation diagnostics without owning execution."""
        if state is not None:
            self._last_continuation_state = state
        if action is not None:
            self._last_continuation_action = action
        if action_status is not None:
            self._last_continuation_action_status = action_status
        if response is not None:
            self._last_continuation_response = response[:MAX_DIAGNOSTIC_RESPONSE_CHARS]

    async def _on_body_event(self, event: BodyOrientationChanged) -> None:
        if not event.source.startswith("reflex:"):
            return
        await self._consider(observation_from_body_orientation(event))

    async def _on_platform_event(self, event: Event) -> None:
        assert isinstance(event, (ThermalWarningRaised, ThermalWarningCleared))
        if event.source != "platform_monitor":
            return
        await self._consider(observation_from_platform_transition(event))

    async def _on_temporal_event(self, event: TemporalFollowupDue) -> None:
        if event.source != "temporal_followup":
            return
        if self._current_goal() is not event.bound_goal:
            LOGGER.info(
                "[ATTENTION] event=temporal_followup_due decision=suppressed "
                "reason=goal_changed"
            )
            return
        if (bool(self.coordinator.current_autonomous_episodes)
                or self.coordinator.current_operator is not None
                or self.coordinator.operator_waiting):
            LOGGER.info(
                "[ATTENTION] event=temporal_followup_due decision=deferred reason=in_flight"
            )
            return
        if self._routine_block():
            return
        claimed = self._claim_temporal_due(
            event.bound_goal, delay_seconds=event.delay_seconds, purpose=event.purpose
        )
        if claimed is None:
            return
        # claim_due and _consider contain no suspension point: the temporal slot
        # remains occupied until this new single-flight episode is accepted.
        await self._deliver_claimed_temporal(claimed)

    async def _deliver_claimed_temporal(self, event: TemporalFollowupDue) -> None:
        await self._consider(
            observation_from_temporal_followup(event), required_goal=event.bound_goal
        )

    async def _consider(
        self, observation: SemanticObservation, *, required_goal: object | None = None,
    ) -> None:
        if observation.kind not in ("temporal_followup_due", "thermal_warning_raised",
                                    "memory_pressure_raised", "power_attention_required"):
            if reason := self._routine_block():
                LOGGER.info("[ATTENTION] event=%s decision=suppressed reason=%s",
                            observation.kind, reason)
                return
        if not self._is_running() or not self._backend_available or not self._has_active_goal():
            return
        if (bool(self.coordinator.current_autonomous_episodes)
                or self.coordinator.current_operator is not None
                or self.coordinator.operator_waiting):
            LOGGER.info("[ATTENTION] event=%s decision=suppressed reason=in_flight",
                        observation.kind)
            return
        stimulus = AttentionStimulus(observation)
        goal = self._current_goal()
        goal_id = getattr(goal, "id", None)
        if goal is None or goal_id is None:
            return
        episode = self.coordinator.try_start(
            stimulus.kind, stimulus.source, concern_for_stimulus(stimulus), goal_id
        )
        if episode is None:
            LOGGER.info("[ATTENTION] event=%s decision=suppressed reason=in_flight",
                        observation.kind)
            return
        self._last_trigger = stimulus.kind
        self._last_source = stimulus.source
        self._last_response = None
        self._last_action = None
        self._last_action_status = None
        self._last_continuation_state = "not_run"
        self._last_continuation_action = None
        self._last_continuation_action_status = None
        self._last_continuation_response = None
        self._last_outcome_state = "not_run"
        self._last_goal_closure = "none"
        self._last_outcome_response = None
        self._last_inspection_state = "not_run"
        self._last_inspection_area = None
        self._last_inspection_status = None
        self._last_visual_state = "not_run"
        self._last_visual_focus = None
        self._last_visual_status = None
        self._state = "in_flight"
        self._task = asyncio.create_task(
            self._reflect(stimulus, episode, goal, required_goal=required_goal),
            name="initiative:goal_attention",
        )
        self._task.add_done_callback(self._attention_done)

    def _attention_done(self, task: asyncio.Task[None]) -> None:
        """Release only the temporal handoff after the current task fully ends."""
        if not self._is_running():
            return
        asyncio.create_task(self._release_temporal_due())

    async def _release_temporal_due(self) -> None:
        """Atomically claim and accept due work when attention is actually idle."""
        if (bool(self.coordinator.current_autonomous_episodes)
                or self.coordinator.current_operator is not None
                or self.coordinator.operator_waiting):
            return
        if self._routine_block():
            return
        due = self._claim_temporal_due(self._current_goal())
        if due is None:
            return
        # Neither this await nor the nested _consider suspends before it installs
        # the new attention task, so no observation can win after the claim.
        await self._deliver_claimed_temporal(due)

    async def release_temporal_due(self) -> None:
        """Offer deferred temporal work after externally owned attention closes."""
        await self._release_temporal_due()

    async def _reflect(
        self, stimulus: AttentionStimulus, episode: AttentionEpisode, bound_goal: object,
        *, required_goal: object | None = None,
    ) -> None:
        # Temporal acceptance and task execution are separate event-loop turns.
        # Recheck immediately before application cognition captures its episode goal.
        if ((required_goal is not None and bound_goal is not required_goal)
                or self._current_goal() is not bound_goal):
            LOGGER.info(
                "[ATTENTION] event=%s decision=suppressed reason=goal_changed",
                stimulus.kind,
            )
            self._state = "idle"
            self._close_episode(episode, "stale_goal")
            return
        try:
            outcome = await self._run_initiative(stimulus, episode)
        except asyncio.CancelledError:
            self._close_episode(episode, "cancelled")
            raise
        except Exception:
            self._state = "failed"
            self._close_episode(episode, "error")
            return
        self._last_response = outcome.response[:MAX_DIAGNOSTIC_RESPONSE_CHARS]
        self._last_action = outcome.action
        self._last_action_status = outcome.action_status
        self._state = "completed"
        if (self._current_goal() is not bound_goal
                and self._last_goal_closure != "completed"):
            self._close_episode(episode, "stale_goal")
        else:
            self._close_episode(episode, "handled" if outcome.action else "no_action")

    def _close_episode(self, episode: AttentionEpisode,
                       reason: EpisodeCompletionReason) -> None:
        self.coordinator.close(episode, reason)
