"""PO-0004 data contract. Cog reads evidence without importing MuJoCo."""
import csv
import io
import itertools
import math
from pathlib import Path

from .motor_envelope import require

ORDER = "PO-0004"
NAME = "Mira Gen 2 balance PO-0004"
DESCRIPTION = "free-body balance and weight-transfer sweep with simulated power faults"
CONTROL = Path("/run/refactory-balance")
WORKER = "6c8dfa720861cccb2e324f7aa0ecc38220ce941bc609ffaef42a462db10bb4db"
EXTRA = (
    " PO-0004 free torso, flat floor. Separate commanded stance from achieved support. "
    "Compare powered vs forced 5.9 V at 0.85 s, both sides and swing angles. Hold 1.1–1.3 s. "
    "Steady needs supported weight, <10 deg tilt and <10 mm/s base speed. Transfer also "
    "needs >=90% weight on stance, other and centre each <=0.05 N, other gap >=0.5 mm "
    "and COM over stance pad throughout. Negative margin means outside. Recovery is separate "
    "(last 150 ms, both feet loaded, slides home, low tilt and speed). Cutoffs cannot pass. "
    "Strike means non-pad contact. PO-0003 added downward loads differ from axial pad reactions. "
    "Describe failure modes, paired timestep disagreements if available, and propose the next "
    "simulation. Avoid gait or hardware conclusions. Grid counts are not probabilities.")
AXES = ("cranks_deg", "swing_deg", "stance", "pack_V", "cut", "step_us")
FIELDS = ("stance_deg", "other_deg", *AXES[1:], "stance_N", "other_N", "centre_N",
          "min_stance_N", "max_other_N", "min_gap_mm", "com_shift_mm", "com_margin_mm",
          "peak_tilt_deg", "end_tilt_deg", "peak_crank_Nm", "peak_up_axis_N", "peak_down_axis_N",
          "max_closure_mm", "overrun_mm", "min_V", "cutoff", "body_strike",
          "end_slide_mm", "end_speed_mm_s", "isolated_ms", "steady", "transfer", "recovered")


def count(plan):
    if not isinstance(plan, dict) or set(plan) != set(AXES):
        raise ValueError("Expected six balance axes")
    for k in AXES:
        items = plan[k]
        if not isinstance(items, list) or not 1 <= len(items) <= 16:
            raise ValueError(k)
        for i, v in enumerate(items):
            if k == "cranks_deg":
                ok = (isinstance(v, list) and len(v) == 2 and
                      all(type(x) is int for x in v) and min(v) >= 0 and max(v) <= 120)
            elif k == "stance":
                ok = v in ("Left", "Right")
            elif k == "pack_V":
                ok = type(v) in (int, float) and 6.4 <= v <= 8.4
            else:
                ok = type(v) is int and v in {"swing_deg": range(-25, 26),
                                                "cut": (0, 1), "step_us": (250, 500)}[k]
            if not ok or v in items[:i]:
                raise ValueError(k)
    n = math.prod(map(len, plan.values()))
    if n > 720:
        raise ValueError("At most 720 cases")
    return n


FLAGS = ("steady", "transfer", "recovered", "cutoff", "body_strike")


def summarize(plan, table):
    n = count(plan)
    reader = csv.reader(io.StringIO(table), strict=True)
    require(tuple(next(reader, ())) == FIELDS)
    grid = itertools.product(*(plan[k] for k in AXES))
    rows = []
    for expected, row in itertools.zip_longest(grid, reader):
        require(expected and row and len(row) == len(FIELDS))
        pair, swing, stance, voltage, cut, step = expected
        r = {k: v if k == "stance" else float(v) for k, v in zip(FIELDS, row)}
        require(all(math.isfinite(v) for k, v in r.items() if k != "stance"))
        require(list(r.values())[:7] == [*pair, swing, stance, voltage, cut, step])
        require(all(r[k] in (0, 1) for k in FLAGS))
        require(0 <= r["isolated_ms"] <= 950 and r["cutoff"] >= cut)
        require(0 <= r["end_tilt_deg"] <= r["peak_tilt_deg"] <= 180)
        require(min(r[k] for k in ("peak_crank_Nm", "peak_up_axis_N", "peak_down_axis_N",
                                    "max_closure_mm", "overrun_mm", "end_slide_mm", "end_speed_mm_s")) >= 0)
        if r["steady"] or r["recovered"]:
            require(not r["cutoff"] and not r["body_strike"] and
                    r["max_closure_mm"] <= .1 and r["overrun_mm"] <= .25)
        if r["steady"]:
            require(6.8 <= r["stance_N"] + r["other_N"] + r["centre_N"] <= 7.54)
        if r["transfer"]:
            require(r["steady"] and r["min_stance_N"] >= 6.4527 and r["max_other_N"] <= .05
                    and r["centre_N"] <= .05 and r["min_gap_mm"] >= .5
                    and r["com_margin_mm"] >= 0 and r["isolated_ms"] >= 199)
        if r["recovered"]:
            require(r["end_slide_mm"] <= .5 and r["end_speed_mm_s"] <= 10 and r["end_tilt_deg"] <= 5)
        rows.append(r)

    def counts(group):
        return dict(cases=len(group), **{k: int(sum(r[k] for r in group)) for k in FLAGS})

    def describe(group):
        return dict(**counts(group), **{k: max(r[k] for r in group) for k in (
            "peak_tilt_deg", "peak_crank_Nm", "peak_up_axis_N", "peak_down_axis_N",
            "isolated_ms", "max_closure_mm", "overrun_mm")})

    out = dict(cases=n)
    for cut in plan["cut"]:
        group = [r for r in rows if r["cut"] == cut]
        info = describe(group)
        for key in ("swing_deg", "stance", "pack_V"):
            info[key] = {str(v): counts([r for r in group if r[key] == v]) for v in plan[key]}
        out["fault" if cut else "normal"] = info
    fields = (*FIELDS[:10], "min_gap_mm", "com_shift_mm", "com_margin_mm", "recovered")
    out["neutral_example"] = next(({k: r[k] for k in fields} for r in rows
                                   if not any(r[k] for k in (*FIELDS[:3], "cut"))), None)
    steady = [r for r in rows if r["steady"]]
    if steady:
        best = max(steady, key=lambda r: r["stance_N"])
        out["highest_steady_stance"] = {k: best[k] for k in fields}
        out["best_steady_min_margin_mm"] = max(r["com_margin_mm"] for r in steady)
        out["best_steady_min_gap_mm"] = max(r["min_gap_mm"] for r in steady)
    if len(plan["step_us"]) == 2:
        out["paired_steps"] = dict(pairs=n//2, disagreements={
            k: sum(a[k] != b[k] for a, b in zip(rows[::2], rows[1::2])) for k in FLAGS})
    return out


def highlights(stats):
    out = {k: stats[k] for k in ("neutral_example", "highest_steady_stance",
                                 "best_steady_min_margin_mm", "best_steady_min_gap_mm",
                                 "paired_steps") if k in stats}
    for key in ("normal", "fault"):
        if key in stats:
            out[key] = {k: v for k, v in stats[key].items() if not isinstance(v, dict)}
    return out
