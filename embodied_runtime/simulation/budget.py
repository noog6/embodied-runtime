"""Operator-defined research allowances shared across simulation Jobs in one store."""

from dataclasses import dataclass, replace
from decimal import Decimal
import math
import os

from embodied_runtime.config import DailyLimits
from embodied_runtime.monetary import add_usd, parse_usd, usd_string
from .resources import Limits


def _seconds(name, default):
    try:
        value = int(os.environ.get("EMBODIED_SIMULATION_DAILY_" + name + "_S", default))
    except ValueError:
        raise ValueError(f"invalid daily {name} limit") from None
    if not 0 <= value <= 86400:
        raise ValueError(f"daily {name} limit outside 0..86400")
    return value


@dataclass(frozen=True)
class Allowance:
    day: str
    timezone: str
    cpu_s: int
    wall_s: int
    usd: Decimal | None

    @classmethod
    def load(cls, now, zone, configured=DailyLimits()):
        raw = os.environ.get("EMBODIED_SIMULATION_DAILY_USD", configured.usd)
        usd = parse_usd(raw)
        if raw is not None and usd is None:
            raise ValueError("invalid simulation daily USD threshold")
        return cls(now.astimezone(zone).date().isoformat(), str(zone),
                   _seconds("CPU", configured.cpu_s), _seconds("WALL", configured.wall_s), usd)

    def describe(self, usage):
        known = add_usd(Decimal(usage.get("reported_usd", "0")),
                        Decimal(usage.get("estimated_usd", "0")))
        cpu = max(0, self.cpu_s * 1000 - usage.get("cpu_ms", 0))
        wall = max(0, self.wall_s * 1000 - usage.get("wall_ms", 0))
        incomplete = any(usage.get(key) for key in ("unknown_calls", "open_episodes", "unmetered_episodes"))
        reason = None
        if min(cpu, wall) < 1000:
            reason = "daily simulation time exhausted"
        elif self.usd is not None:
            if known >= self.usd:
                reason = "daily simulation cognition threshold reached"
            elif incomplete:
                reason = "simulation cognition cost incomplete"
        return dict(day=self.day, timezone=self.timezone,
                    cpu_limit_s=self.cpu_s, wall_limit_s=self.wall_s,
                    cpu_remaining_s=cpu / 1000, wall_remaining_s=wall / 1000,
                    cognition_threshold_usd=None if self.usd is None else usd_string(self.usd),
                    known_usd=usd_string(known), cost_complete=not incomplete,
                    new_episode_blocked=reason, usage=usage.copy())

    def admit(self, store, *, begin=False):
        with store.simulation_day(self.day, write=begin) as usage:
            view = self.describe(usage)
            if view["new_episode_blocked"]:
                raise RuntimeError(view["new_episode_blocked"])
            if begin:
                usage["open_episodes"] = usage.get("open_episodes", 0) + 1
            return view

    def finish_episode(self, store, calls):
        with store.simulation_day(self.day, write=True) as usage:
            usage["open_episodes"] -= 1
            usage["episodes"] = usage.get("episodes", 0) + 1
            usage["provider_calls"] = usage.get("provider_calls", 0) + len(calls)
            if not calls:
                usage["unmetered_episodes"] = usage.get("unmetered_episodes", 0) + 1
            for basis, amount in calls:
                if amount is None:
                    usage["unknown_calls"] = usage.get("unknown_calls", 0) + 1
                else:
                    key = basis + "_usd"
                    usage[key] = usd_string(add_usd(Decimal(usage.get(key, "0")), amount))

    def reserve(self, store):
        limits = Limits.load()
        with store.simulation_day(self.day, write=True) as usage:
            view = self.describe(usage)
            cpu = min(limits.cpu_s, int(view["cpu_remaining_s"]))
            wall = min(limits.wall_s, int(view["wall_remaining_s"]))
            if min(cpu, wall) < 1:
                raise RuntimeError("daily simulation time exhausted")
            for key, seconds in (("cpu_ms", cpu), ("wall_ms", wall)):
                usage[key] = usage.get(key, 0) + seconds * 1000
            usage["open_workers"] = usage.get("open_workers", 0) + 1
        return replace(limits, cpu_s=cpu, wall_s=wall)

    def settle(self, store, limits, *, cpu_s=None, wall_s=None):
        # A missing measurement retains its entire reservation, including after a crash.
        with store.simulation_day(self.day, write=True) as usage:
            for name, actual in (("cpu", cpu_s), ("wall", wall_s)):
                if type(actual) in (int, float) and math.isfinite(actual) and actual >= 0:
                    usage[name + "_ms"] += math.ceil(actual * 1000) - getattr(limits, name + "_s") * 1000
            usage["open_workers"] -= 1
            return self.describe(usage)
