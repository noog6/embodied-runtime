"""Linux resource snapshots and operator-owned simulation budgets."""

from dataclasses import asdict, dataclass, field
import os
from pathlib import Path


@dataclass(frozen=True)
class Limits:
    start_mib: int = 128
    reserve_mib: int = 72
    address_mib: int = 192
    cpu_s: int = 60
    wall_s: int = 90
    thermal_c: int = 75

    @classmethod
    def load(cls):
        values = {}
        for name, default in asdict(cls()).items():
            key = "EMBODIED_SIMULATION_" + name.upper()
            try:
                value = int(os.environ.get(key, default))
            except ValueError:
                raise ValueError(f"{key} must be a positive integer") from None
            if not 1 <= value <= 65535:
                raise ValueError(f"{key} outside 1..65535")
            values[name] = value
        limits = cls(**values)
        if limits.reserve_mib > limits.start_mib or limits.thermal_c > 100:
            raise ValueError("reserve must not exceed start memory and thermal cutoff must be <= 100 C")
        return limits


def memory():
    fields = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            name, _, value = line.partition(":")
            if name in ("MemAvailable", "SwapFree", "SwapTotal"):
                fields[name] = int(value.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    swap = (fields["SwapTotal"] - fields["SwapFree"]
            if "SwapTotal" in fields and "SwapFree" in fields else None)
    return fields.get("MemAvailable"), swap


def temperature():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def worker_peak(pid):
    # VmHWM belongs to the current executable's address space. ru_maxrss
    # can retain the pre-exec high-water mark of a large Python parent.
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


class Refusal(RuntimeError):
    def __init__(self, reason, phase, measurements):
        super().__init__(reason)
        self.phase = phase
        self.measurements = measurements


@dataclass
class Monitor:
    limits: Limits
    data: dict = field(default_factory=dict)

    def peak(self, key, value):
        if value is not None and (self.data.get(key) is None or value > self.data[key]):
            self.data[key] = value

    def check(self, pid=None):
        available, swap = memory()
        temp = temperature()
        phase = "admission" if pid is None else "running"
        threshold = self.limits.start_mib if pid is None else self.limits.reserve_mib
        if pid is None:
            self.data.update(limits=asdict(self.limits), available_before_kib=available,
                             available_min_kib=None, swap_before_kib=swap,
                             peak_rss_kib=None, peak_zone0_c=None)
        else:
            self.peak("peak_rss_kib", worker_peak(pid))
            low = self.data["available_min_kib"]
            if available is not None and (low is None or available < low):
                self.data["available_min_kib"] = available
        self.peak("peak_zone0_c", temp)
        self.peak("swap_peak_kib", swap)
        if temp is not None and temp >= self.limits.thermal_c:
            raise Refusal("thermal cutoff reached", phase, self.data)
        if available is None:
            raise Refusal("MemAvailable unavailable", phase, self.data)
        if available < threshold * 1024:
            raise Refusal(f"less than {threshold} MiB available", phase, self.data)

    def finish(self):
        available, swap = memory()
        before = self.data["swap_before_kib"]
        self.data.update(available_after_kib=available, swap_after_kib=swap,
                         swap_delta_kib=None if before is None or swap is None else swap - before)
