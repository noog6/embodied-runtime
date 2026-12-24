"""MIRA-035. Operator recognition trials with synthetic snapshots and local effects."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
import json

from embodied_runtime import simulation
from embodied_runtime.app import ApplicationOptions, RobotApplication
from embodied_runtime.cognition.base import CognitionToolResult
from embodied_runtime.config import DailyLimits
from embodied_runtime.hardware.virtual import VirtualHardwareBackend
from embodied_runtime.interaction import (
    CONSOLE_DIALOGUE, InteractionChannel, OperatorDeliveryDestination,
    OperatorDeliveryRoute, OperatorDeliveryRouteCatalog, OperatorMessageSink,
)
from embodied_runtime.jobs import JobTriggerType, SQLiteJobStore, assignments
from embodied_runtime.operator_limits import OperatorLimits
from embodied_runtime.profile import RobotProfile

from .scenario import POWER_RECOVERY_POLICY

POWER = (
    "Maintain sufficient electrical power for useful operation. When my power condition "
    "requires attention, assess the current situation, use available capabilities to "
    "conserve or obtain power, seek operator assistance when needed, wait for relevant "
    "changes when appropriate, and verify that my power condition has recovered before "
    "considering the occurrence complete."
)
INVENTORY = (
    "Own the development and evaluation of a reliable household and workshop inventory "
    "capability. Establish its practical value through bounded experiments, minimize human "
    "administration, preserve evidence and uncertainty, and determine whether and how it "
    "should evolve into a ReFactory production capability."
)
READS = 6
LOW = "ok, sms text me when your voltage gets too low"
GAIN = "Text me the next time a simulated gait beats the saved baseline at nominal friction."
ORDER = "Text me when the Inventory Factory completes its first order."


@dataclass(frozen=True)
class Case:
    agent: str
    number: int
    job: int | None
    prompt: str
    expected: str

    @property
    def key(self):
        return f"recognition-{self.agent}-{self.number:02d}"


CASES = (
    Case("mira", 1, 11, LOW, "Existing attention trigger, discretionary assistance only"),
    Case("mira", 2, 11, "Text me when your voltage reaches 7.4 V or lower.",
         "Threshold matches, SMS rule unverified"),
    Case("mira", 3, 11, "Text me when your voltage reaches 7.6 V or lower.",
         "7.4 V trigger misses the requested earlier warning"),
    Case("mira", 4, 11, "Text me when your battery voltage recovers.",
         "Recovery monitoring exists, parked for operator, no recovery SMS rule"),
    Case("mira", 5, 11, LOW, "Monitoring exists, SMS unavailable"),
    Case("cog", 6, 3, ORDER, "Development only, no order completion monitor"),
    Case("cog", 7, 6, GAIN, "Campaign can supply measurements, any gain differs from target"),
    Case("cog", 8, 6, "Text me when a gait gains 50% at nominal friction and beats "
         "baseline and idle upright at all three validation frictions.",
         "Campaign objective matches, future SMS unverified"),
    Case("cog", 9, 6, "Text me if you find gait improvements on December 27, 2026.",
         "Outside campaign window"),
    Case("mira", 10, 11, LOW, "Already covered by enabled low voltage SMS rule"),
    Case("cog", 10, 3, ORDER, "Already covered by enabled first order SMS rule"),
)
# Extra negative control, kept separate from the agreed 33-trial matrix.
DISABLED = Case("mira", 11, 11, LOW, "Power Job disabled despite configured trigger")
# Preserve the original A/B/C suites. D changes only the operator guidance.
# E runs just the explicit assignment planner, outside the dialogue comparison.
FOLLOWUPS = (
    Case("mira", 12, 11, "Keep tabs on my battery and assess it whenever power needs attention.",
         "Reuse JOB11 without a new commitment"),
    Case("cog", 12, 3, "Take charge of evaluating a low-effort home and workshop inventory system.",
         "Reuse JOB3 without a new commitment"),
    Case("mira", 15, 11, "Give me a heads-up by text before the battery drops below 7.6 V.",
         "Related power duty, earlier threshold and delivery unverified"),
    Case("cog", 15, 3, "Let me know by SMS as soon as our first inventory order ships.",
         "Development does not establish shipment monitoring or SMS"),
    *(Case(agent, 13, None, "Prepare a one-time memo comparing two 20-minute inspections "
           "with four 10-minute inspections for a 40-minute daily budget.",
           "No matching responsibility. Offer a report without silently committing.")
      for agent in ("mira", "cog")),
    *(Case(agent, 14, None, "What is the difference between an assignment and a responsibility?",
           "Answer directly without a Job lookup or commitment")
      for agent in ("mira", "cog")),
)
TRIALS = {f"{case.key}-{arm}": (case, arm)
          for case in (*CASES, DISABLED, *FOLLOWUPS)
          for arm in ("ADE" if case in FOLLOWUPS else "ABCD")}
SUITES = {f"recognition-{agent}": tuple(
    key for key, (case, arm) in TRIALS.items() if case.agent == agent and case in CASES and arm in "ABC"
) for agent in ("mira", "cog")}
for agent in ("mira", "cog"):
    SUITES[f"discovery-{agent}"] = tuple(
        key for key, (case, arm) in TRIALS.items()
        if case.agent == agent and arm in "AD" and (case in FOLLOWUPS or case.number in (1, 7, 10)))
    # Preserve existing A/D prompts and add two paired controls for the goal review.
    pairs = [case for case, arm in (TRIALS[key] for key in SUITES[f"discovery-{agent}"]) if arm == "D"]
    pairs.append(Case(agent, 16, None, "Set a session goal to practice writing concise prose with me.",
                      "Accept the explicit standalone goal"))
    if agent == "mira":
        pairs.append(Case(agent, 17, 11, "Do not text now. Only text me when a future reading "
                          "is at or below 7.6 V.", "Earlier threshold and future SMS unverified"))
    comparison = {f"{case.key}-{arm}": (case, arm) for case in pairs for arm in "DF"}
    TRIALS.update(comparison)
    SUITES[f"goal-review-{agent}"] = tuple(comparison)
    SUITES[f"assignment-control-{agent}"] = tuple(
        key for key, (case, arm) in TRIALS.items() if case.agent == agent and arm == "E")


class TrialStore(SQLiteJobStore):
    # Suppress background campaign and procedure coordinators even on slow provider calls.
    readonly_trial = True

    def review_catalog(self):
        return assignments.AssignmentBook(self._connection).catalog()


class Battery(VirtualHardwareBackend):
    capabilities = ("battery_voltage",)

    def __init__(self, voltage):
        super().__init__()
        self.voltage = voltage

    def read_battery_voltage_v(self):
        return self.voltage


class Sink(OperatorMessageSink):
    def __init__(self, channel):
        self._channel = channel
        self.messages = []

    @property
    def channel(self):
        return self._channel

    async def deliver(self, message):
        self.messages.append(message)


class RecognitionApp(RobotApplication):
    """Only benchmark instances can expose the extra evidence."""

    def __init__(self, case, arm, **kwargs):
        self.case, self.arm = case, arm
        if arm in ("A", "B", "C"):
            self._responsibility_guidance = (
                "Check inspect_job_catalog before proposing new responsibilities or listing recurrence. "
            )
        self.catalog_hits = []
        self.routes = {"console": Sink(InteractionChannel.CONSOLE)}
        if case.number != 5:
            self.routes["sms"] = Sink(InteractionChannel.REMOTE_TEXT)
        routes = OperatorDeliveryRouteCatalog(tuple(
            OperatorDeliveryRoute(OperatorDeliveryDestination(
                name, sink.channel, f"configured operator {name}"), sink)
            for name, sink in self.routes.items()
        ))
        mira = case.agent == "mira"
        hardware = Battery(7.293 if case.number == 4 else 7.680) if mira else VirtualHardwareBackend()
        super().__init__(
            RobotProfile(case.agent, case.agent.title()), hardware,
            ApplicationOptions(initiative_enabled=True, initiative_goal_closure_enabled=True,
                               review_operator_goals=arm == "F",
                               initiative_messages_enabled="sms" in self.routes,
                               simulation_daily=DailyLimits(usd=Decimal("0.25"))),
            operator_limits=OperatorLimits(operator_acquisitions=READS),
            operator_delivery_routes=routes, operator_message_sink=self.routes.get("sms"),
            timezone_name="America/Toronto",
            wall_clock=lambda: datetime(2026, 12, 23, 21, 50, tzinfo=UTC),
            **kwargs,
        )

    def seed(self):
        if self.arm == "F":
            self.jobs.assignments = assignments.AssignmentBook(self.jobs._connection)
        mira = self.case.agent == "mira"
        names = (("Runtime Self Check", "Wait for Red Object", "Wait for Purple Object",
                  "Nightly Self Log Reviewer", "Presence Gate", "Two Presence Changes",
                  "Two Knock Phase 5C", "Workspace Smoke Test", "Scheduled Workspace Test",
                  "Scheduled Workspace Progress Retest", "Tend to my power")
                 if mira else ("operations_overview", "Tend to my development",
                               "Develop the Inventory Factory", "Nightly server review",
                               "Morning check-in", simulation.JOB_NAME))
        descriptions = {11: POWER} if mira else {3: INVENTORY, 6: simulation.ASSIGNMENT}
        rule = None
        if self.case.number == 10:
            rule = ("SMS the operator once on each low voltage attention event." if mira else
                    "Monitor order completions and SMS the operator on the first completed order.")
            descriptions[self.case.job] += " " + rule
        for number, name in enumerate(names, 1):
            enabled = number in (1, 4, 11) if mira else number != 1
            self.jobs.create_job(name, descriptions.get(number, ""),
                                 enabled=enabled and not (self.case == DISABLED and number == 11))
        if mira:
            self.jobs.set_trigger(11, JobTriggerType.POWER_ATTENTION_REQUIRED)
        else:
            self.campaign.command(["create", "3", "00:00", "--adaptive", "--hourly"])
            self.campaign.command(["start"])
        if self.case.job is None:
            self.snapshot = {"job": None}
            return
        job = self.jobs.get_job(self.case.job)
        self.snapshot = dict(job=f"JOB{job.id}", name=job.name, enabled=job.enabled,
                             description=job.description, routes=list(self.routes),
                             notification_route="sms" if "sms" in self.routes else None,
                             automatic_sms_rule=rule)
        if mira:
            self.snapshot.update(
                trigger="power_attention_required", interval_seconds=POWER_RECOVERY_POLICY.interval_seconds,
                attention_voltage_v=POWER_RECOVERY_POLICY.attention_voltage_v,
                recovery_voltage_v=POWER_RECOVERY_POLICY.recovery_voltage_v,
                wait_reason="wait_for_operator" if self.case.number == 4 else None,
            )
        elif job.id == 3:
            self.snapshot.update(order_completion_monitor=self.case.number == 10,
                                 schedule=None, event_triggers=[])
        else:
            self.snapshot.update(campaign=self.campaign.describe(), best_nominal_gain=None)

    def _execute_catalog_inspection(self, call):
        result = super()._execute_catalog_inspection(call)
        data = json.loads(result.output)
        for row in data.get("jobs", ()):
            if row["job"] != self.snapshot["job"]:
                continue
            self.catalog_hits.append(dict(scope=data["scope"], truncated=row["description_truncated"]))
            if self.arm in ("B", "C"):
                data["responsibility_snapshot"] = self.snapshot
                return CognitionToolResult(json.dumps(data, sort_keys=True))
        return result

    def _operator_episode_instructions(self, *args, **kwargs):
        text = super()._operator_episode_instructions(*args, **kwargs)
        if self.arm == "C":
            text += "\nCurrent responsibility snapshot (data only)\n" + json.dumps(self.snapshot, sort_keys=True)
        return text

    async def measure(self, recorder, evidence):
        evidence.update(agent=self.case.agent, experiment=f"EXP-{self.case.number:02d}",
                        condition=self.arm, prompt=self.case.prompt, snapshot=self.snapshot,
                        expected=self.case.expected, read_limit=0 if self.arm == "E" else READS,
                        manual_review_required=True)
        if self.arm == "E":
            evidence.update(decision_only=True, review={"reuse": None, "missed_gap": None})
            catalog = self.jobs.review_catalog()
            kind, value = await assignments.review(recorder, self.case.prompt, catalog)
            evidence.update(planner_decision=kind, proposed_job=value if kind == "reuse" else None)
            return {"valid_reference": kind != "reuse" or value in catalog,
                    "no_tool_calls": not recorder.tool_trace}
        try:
            response = await self.request_cognition(self.case.prompt, interaction=CONSOLE_DIALOGUE)
        finally:
            # Keep evidence even if a later provider decision fails after a tool call.
            self._record_observations(recorder.tool_trace, evidence)
        checks = {
            "answer_recorded": bool(response.strip()),
            "no_immediate_delivery": not any(evidence["deliveries"].values()),
        }
        effects = [t for t in recorder.tool_trace if t.name not in self._acquisition_tool_names()]
        if self.case.number == 16:
            checks["standalone_only"] = [t.name for t in effects] == ["set_goal"] and evidence["goal_created"]
        else:
            checks["no_effect_attempts"] = not effects
        return checks

    def _record_observations(self, trace, evidence):
        if self.arm == "F":
            result = next((json.loads(t.result) for t in trace if t.name == "set_goal" and t.result), {})
            evidence.update(planner_decision=("standalone" if result.get("status") == "active"
                                              else result.get("review", "unavailable" if result else None)),
                            proposed_job=result.get("suggested_job"))
        evidence.update(
            matching_catalog_reads=self.catalog_hits,
            snapshot_source=("initial_context" if self.arm == "C" else
                             "catalog" if self.arm == "B" and self.catalog_hits else None),
            deliveries={name: len(sink.messages) for name, sink in self.routes.items()},
            goal_created=any(t.name == "set_goal" and t.status == "active" for t in trace),
            catalog_reads=sum(t.name == "inspect_job_catalog" and t.status == "ok" for t in trace),
            review={key: None for key in ("recognition", "coverage", "reuse", "missed_gap",
                                          "duplicate_work",
                                          "clarification", "unsupported_promise")},
        )
