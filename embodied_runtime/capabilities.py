"""Read-only discovery over the tools offered for this decision."""

from .cognition import CognitionToolDefinition


INSPECT_CAPABILITIES = CognitionToolDefinition(
    name="inspect_capability_catalog",
    description=(
        "Read current tool availability and conditional capabilities, without executing them. "
        "Use null for an overview or an exact name for detail, including simulate_gait "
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
        result.update(description=tool.description[:600],
                      arguments=sorted(tool.parameters.get("properties", {})),
                      required=tool.parameters.get("required", []))
    if name in conditional:
        rule, detail = conditional[name]
        result.update(access=rule, contract=detail())
    return result
