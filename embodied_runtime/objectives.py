"""Pure, versioned comparisons over adapter-supplied measurements."""

from dataclasses import dataclass
from fractions import Fraction
import math
import operator


@dataclass(frozen=True)
class Measurement:
    unit: str
    value: int | float | None
    source: str


OPERATORS = {"lt": operator.lt, "le": operator.le, "gt": operator.gt, "ge": operator.ge}


def number(value):
    """Compare recorded decimal values exactly, including strict boundaries."""
    if type(value) in (float, int) and math.isfinite(value):
        return Fraction(str(value))
    raise ValueError("expected a finite number")


def verdict(checks):
    states = [check["status"] for check in checks]
    if "fail" in states:
        return "fail"
    if not states or "unknown" in states:
        return "unknown"
    return "pass"


def evaluate(objective, measurements):
    """Evaluate a conjunction. Only the adapter defines names, units and evidence."""
    if (not isinstance(objective, dict) or objective.keys() != {"version", "all"}
            or type(objective["version"]) is not int or objective["version"] != 1
            or not isinstance(objective["all"], list) or not 1 <= len(objective["all"]) <= 16):
        raise ValueError("expected v1 objective with 1–16 comparisons")
    checks = []
    for rule in objective["all"]:
        required = {"metric", "unit", "op", "threshold"}
        if (not isinstance(rule, dict) or rule.keys() not in (required, required | {"divide_by"})
                or not isinstance(rule["op"], str) or rule["op"] not in OPERATORS):
            raise ValueError("unsupported comparison")
        names = [rule["metric"]]
        if "divide_by" in rule:
            names.append(rule["divide_by"])
        if any(not isinstance(name, str) or name not in measurements for name in names):
            raise ValueError("unsupported measurement")
        operands = [measurements[name] for name in names]
        unit = operands[0].unit
        if (any(m.unit != unit for m in operands)
                or rule["unit"] != ("ratio" if len(names) == 2 else unit)):
            raise ValueError("incompatible units")
        threshold = number(rule["threshold"])
        result = dict(rule=rule, status="unknown",
                      evidence={name: vars(measurements[name]).copy() for name in names})
        checks.append(result)
        if any(m.value is None for m in operands):
            result["reason"] = "missing measurement"
            continue
        value = number(operands[0].value)
        if len(names) == 2:
            divisor = number(operands[1].value)
            if divisor <= 0:
                result["reason"] = "nonpositive denominator"
                continue
            value /= divisor
        result["status"] = "pass" if OPERATORS[rule["op"]](value, threshold) else "fail"
    return {"version": 1, "status": verdict(checks), "checks": checks}
