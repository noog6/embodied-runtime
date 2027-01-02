"""PO-0005 trajectory screen. Keep physics and private traces in the worker."""
import csv
import io
import itertools
import math
from pathlib import Path
import re

from .motor_envelope import require

ORDER = "PO-0005"
NAME = "Mira Gen 2 dynamic locomotion PO-0005"
DESCRIPTION = "open-loop Penguin, Tripod, Shuffle and Rocker simulation study"
CONTROL = Path("/run/refactory-dynamics")
WORKER = "fdaedc184392fa792531c5009855553db38c3af1bc049af519b18e4e531ded52"
EXTRA = (
    " PO-0005. Compare open-loop strategies for Mira over three cycles plus return. "
    "Penguin alternates lift, Tripod folds the legs for centre support, Shuffle uses "
    "partial unloading, Rocker adds common hip pitch. Report paired timestep agreement "
    "and dependence on lead side. Counts describe grid points. A candidate settles "
    "(last 150 ms under 5 deg and 10 mm/s, no strike, cutoff or fall at 45 deg), "
    "advances at least 10 mm net with <=10 mm lateral drift and <=10 deg yaw, "
    "closure <0.1 mm and overrun <0.25 mm. Never rank falls by distance. "
    "Contact times are cumulative before failure during cycles. Centre >=0.5 N, "
    "isolated foot >=6.45 N with remaining pads each <=0.05 N. These proxy measures "
    "cannot demonstrate clearance, sustained walking or hardware readiness. "
    "Only aggregates are supplied. Recommend a next simulation.")
AXES = ("strategy", "level", "period_ms", "lead", "pack_V", "step_us")
OPTIONS = (("Penguin", "Tripod", "Shuffle", "Rocker"), (1, 2, 3), (480, 760, 1040),
           ("Left", "Right"), (6.4, 7.4, 8.4), (500, 250))
FIELDS = (*AXES, "forward_mm", "lateral_mm", "yaw_deg", "peak_tilt_deg", "end_tilt_deg",
          "end_speed_mm_s", "max_closure_mm", "overrun_mm", "peak_crank_Nm", "min_V",
          "centre_ms", "left_only_ms", "right_only_ms", "strike", "cutoff", "fell",
          "settled", "candidate", "trace_sha256")


def count(plan):
    if not isinstance(plan, dict) or set(plan) != set(AXES):
        raise ValueError("Expected six dynamics axes")
    for key, options in zip(AXES, OPTIONS):
        items = plan[key]
        if not isinstance(items, list) or not 1 <= len(items) <= len(options):
            raise ValueError(key)
        for i, v in enumerate(items):
            if type(v) is not type(options[0]) or v not in options or v in items[:i]:
                raise ValueError(key)
    n = math.prod(map(len, plan.values()))
    if n > 192:
        raise ValueError("At most 192 cases")
    return n


FLAGS = ("strike", "cutoff", "fell", "settled", "candidate")


def summarize(plan, table):
    n = count(plan)
    reader = csv.reader(io.StringIO(table), strict=True)
    require(tuple(next(reader, ())) == FIELDS)
    grid = itertools.product(*(plan[k] for k in AXES))
    rows = []
    for args, row in itertools.zip_longest(grid, reader):
        require(args and row and len(row) == len(FIELDS) and row[:6] == list(map(str, args)))
        require(re.fullmatch("[a-f0-9]{64}", row[-1]))
        r = dict(zip(AXES, args))
        r.update(zip(FIELDS[6:-1], map(float, row[6:-1])))
        require(all(math.isfinite(r[k]) for k in FIELDS[6:-1]))
        require(all(r[k] in (0, 1) for k in FLAGS))
        require(0 <= r["end_tilt_deg"] <= r["peak_tilt_deg"] <= 180 and abs(r["yaw_deg"]) <= 180)
        require(min(r[k] for k in FIELDS[11:19]) >= 0)
        require(sum(r[k] for k in FIELDS[16:19]) <= 3*r["period_ms"])
        require(r["peak_tilt_deg"] >= 45 if r["fell"] else r["peak_tilt_deg"] <= 45)
        if r["settled"]:
            require(not (r["strike"] or r["cutoff"] or r["fell"]) and
                    r["end_tilt_deg"] <= 5 and r["end_speed_mm_s"] <= 10)
        if r["candidate"]:
            require(r["settled"] and r["forward_mm"] >= 10 and abs(r["lateral_mm"]) <= 10 and
                    abs(r["yaw_deg"]) <= 10 and r["max_closure_mm"] <= .1 and r["overrun_mm"] <= .25)
        r["trace_sha256"] = row[-1]
        rows.append(r)

    paired = len(plan["step_us"]) == 2
    out = {}
    for strategy in plan["strategy"]:
        group = [r for r in rows if r["strategy"] == strategy]
        info = dict(cases=len(group), **{k: int(sum(r[k] for r in group)) for k in FLAGS})
        info["peak_tilt_deg"] = max(r["peak_tilt_deg"] for r in group)
        for k in FIELDS[16:19]:
            info["max_"+k] = max(r[k] for r in group)
        hits = [r for r in group if r["candidate"]]
        info["candidates_by_lead"] = {s: sum(r["lead"] == s for r in hits) for s in plan["lead"]}
        info["farthest_candidate"] = max(hits, key=lambda r: r["forward_mm"], default=None)
        if paired:
            pairs = list(zip(group[::2], group[1::2]))
            info["step_disagreements"] = {k: sum(a[k] != b[k] for a,b in pairs) for k in FLAGS}
            info["paired_candidates"] = [
                dict(level=a["level"], period_ms=a["period_ms"], lead=a["lead"], pack_V=a["pack_V"],
                     forward_mm=[a["forward_mm"], b["forward_mm"]])
                for a,b in pairs if a["candidate"] and b["candidate"]]
        out[strategy] = info
    return dict(cases=n, by_strategy=out)


def highlights(stats):
    summary = {}
    for key, group in stats["by_strategy"].items():
        facts = {k: group[k] for k in ("cases", *FLAGS, "peak_tilt_deg", "max_centre_ms")}
        if "paired_candidates" in group:
            hits = group["paired_candidates"]
            facts.update(paired=len(hits), candidate_disagreements=group["step_disagreements"]["candidate"],
                         best_pair=max(hits, key=lambda p: min(p["forward_mm"]), default=None))
        summary[key] = facts
    return dict(by_strategy=summary)
