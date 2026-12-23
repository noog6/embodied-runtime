"""Bounded discovery of documented mechanisms and decision-specific tools."""

from .cognition import CognitionToolDefinition


INSPECT_CAPABILITIES = CognitionToolDefinition(
    name="inspect_capability_catalog",
    description=(
        "Read current tool availability and conditional capabilities, without executing them. "
        "Use null for overview, inventory for feature states and baseline, deployment for launch evidence, "
        "changes:<baseline> for comparison or an exact tool name with argument limits. Storage uses inspect_self(area=storage). See simulate_gait "
        "standard and adaptive strategies, campaign state and limits even outside simulation work."
    ),
    parameters={"type": "object", "additionalProperties": False, "required": ["name"],
                "properties": {"name": {"type": ["string", "null"], "maxLength": 80}}},
)


def describe(name, tools, *, scope, conditional):
    """Only advertised tools and explicitly documented exceptions are discoverable."""
    if name is not None and (type(name) is not str or not 1 <= len(name) <= 80):
        raise ValueError("expected a tool name or null")
    offered = {tool.name: tool for tool in tools}
    result = dict(status="ok", scope=scope, source="runtime_capability_catalog",
                  authority="Description only. Only tools offered for the current decision can be requested.")
    if name is None:
        return dict(result, offered=sorted(offered),
                    conditional={key: rule for key, (rule, _) in conditional.items()})
    tool = offered.get(name)
    if tool is None and name not in conditional:
        return dict(result, status="not_listed", offered_here=False)
    result.update(name=name, offered_here=tool is not None)
    if tool is not None:
        # Only static operation schemas, never dynamic destinations or image references.
        if name in {"inspect_self", "workspace_read", "workspace_list", "workspace_read_many",
                    "workspace_edit_many", "workspace_edit", "workspace_diff", "workspace_range", "workspace_search",
                    "workspace_glob", "workspace_write", "shared_workspace_read", "shared_workspace_list"}:
            result["parameters"] = tool.parameters["properties"]
        result.update(description=tool.description[:600],
                      arguments=sorted(tool.parameters.get("properties", {})),
                      required=tool.parameters.get("required", []))
    if name in conditional:
        rule, detail = conditional[name]
        result.update(access=rule, contract=detail())
    return result


# Each entry is an explicit discovery contract, never a dispatch table.
# The order and meaning of the state codes form the v1 comparison format.
_FEATURES = {
    "working_memory": ((), "Recent context only. No durable admission."),
    "persistent_memory": (("recall_memory", "remember"),
                          "Deliberate exact recall. Admission requires direct operator evidence."),
    "conversation_history": (("search_conversation_history", "read_response",
                              "inspect_request", "discover_requests"),
                             "Operator request context required. Historical evidence may be clipped."),
    "job_administration": (("inspect_job_catalog",),
                           "Inspection only here. Job administration belongs to the operator console."),
    "procedures": ((), "Per-Job opt-in. Completed eligible Job work may nominate a candidate. "
                   "Operator reviews and activates. Trials require experiment scope. "
                   "Run snapshots distinguish captured from supplied. No global procedures."),
    "workspace": (("workspace_list", "workspace_read", "workspace_read_many", "workspace_write", "workspace_range",
                   "workspace_glob", "workspace_search", "workspace_diff", "workspace_edit", "workspace_edit_many"),
                  "Exact Job. Operator writes require authorization. Job work is bound to its own workspace."),
    "scheduling": ((), "Operator configures schedules and triggers. "
                   "Both Job and activation must be enabled. Additional schedules need no "
                   "primary schedule or enabled procedure. Check actual runs separately."),
    "initiative": (("schedule_followup",), "Requires enabled initiative and applicable goal and policy."),
    "hardware": (("inspect_self", "orient_body"), "Inspection does not grant physical control."),
    "perception": (("capture_camera_image", "observe_scene"),
                   "Capture needs a running camera and permitted use. Interpretation requires vision."),
    "simulation": (("simulate_gait",), "See simulate_gait for campaign and authorized JobRun prerequisites."),
    "communication": (("deliver_message", "deliver_report", "deliver_image"),
                      "Requires applicable delivery route, authorization and valid evidence."),
}


def inventory(states, offered, *, scope, restricted, successful_reads):
    """Project only documented feature summaries, never store contents or routes."""
    features = {}
    for feature, (names, rule) in _FEATURES.items():
        configured, enabled = states[feature]
        features[feature] = {
            "implemented": True, "configured": configured, "enabled": enabled,
            "offered": [name for name in names if name in offered],
            "restricted": {name: restricted[name] for name in names if name in restricted},
            "successful_reads_this_episode": [name for name in names if name in successful_reads],
            "requirements": rule,
        }
    # Explicit states only. Unknowns are not evidence of absence.
    codes = {None: "?", False: "0", True: "1"}
    baseline = f"v1:{scope}:" + "".join(codes[value] for key in _FEATURES for value in states[key])
    return dict(
        features=features, baseline=baseline,
        comparison="Request changes:<baseline> to compare configured/enabled fields only.",
        evidence="Configuration and current offers do not establish authorization, execution or "
                 "reliability. Empty read evidence means unknown. Check exact receipts or Run results.",
    )


def compare(baseline, current):
    """Compare a caller-retained summary without persisting or trusting its provenance."""
    now = current["baseline"]
    prefix = now[:now.rindex(":") + 1]
    if (len(baseline) != len(now) or not baseline.startswith(prefix)
            or any(c not in "01?" for c in baseline[len(prefix):])):
        raise ValueError("invalid comparison baseline")
    changes = {}
    for index, feature in enumerate(_FEATURES):
        offset = len(prefix) + 2 * index
        for pos, field in enumerate(("configured", "enabled"), offset):
            if baseline[pos] != now[pos]:
                changes.setdefault(feature, {})[field] = current["features"][feature][field]
    return dict(baseline=now, changed_to=changes,
                basis="Caller-supplied comparison only. Verify prior profile and provenance. "
                      "Excludes temporary offers, revisions, authorization and execution.")


def enrich(result, name, snapshot, *, deployment, restricted, successful_reads):
    """Extend the legacy exact tool, simulation and overview results."""
    result["snapshot"] = "At acquisition. Later decisions can have different tools."
    if name in _FEATURES or name in ("inventory", "deployment") or (
            name is not None and name.startswith("changes:")):
        result.pop("offered_here", None)
    if name is None:
        if "inspect_self" in result["offered"]:
            result["inspection"] = {"storage": "inspect_self(area=storage)"}
        result["discovery"] = ["inventory", "deployment", "procedures", "changes:<baseline>"]
        result["restricted"] = restricted
    elif name in ("inventory", "deployment") or name.startswith("changes:"):
        if name == "deployment":
            detail = deployment()
        elif name == "inventory":
            detail = snapshot
        else:
            detail = compare(name.removeprefix("changes:"), snapshot)
        result.update(status="ok", name=name, detail=detail)
    elif name in _FEATURES:
        result.update(status="ok", name=name, detail=snapshot["features"][name])
    else:
        for feature, (names, _) in _FEATURES.items():
            if name in names:
                result.update(status="ok", name=name, implemented=True, feature=feature,
                              detail=snapshot["features"][feature])
                break
        if result["status"] == "ok" or name in restricted:
            result.update(status="ok", name=name, implemented=True, authorization="not_inferred",
                          restriction=restricted.get(name) or (
                              None if result["offered_here"] else "not_offered_in_this_context"),
                          successful_read_this_episode=name in successful_reads)
    return result


def decision_notice(restrictions, remaining, used, recall_configured):
    """Current selection wins over earlier snapshots, including cached ones."""
    prefix = "Catalog results are snapshots. Only current tools can be requested. "
    if not remaining:
        return prefix + "Read budget closed for this decision. Earlier read offers have expired."
    limited = sorted(k for k, v in restrictions.items() if v == "acquisition_stage_limit")
    if limited:
        return prefix + "Stage limit excludes " + ", ".join(limited) + "."
    if recall_configured and used < 2:
        slots = min(remaining, 2 - used)
        return prefix + f"recall_memory expires after {slots} more acquisition(s)."
    return prefix
