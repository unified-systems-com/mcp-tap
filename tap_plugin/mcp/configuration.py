"""The route's operator settings: their schema and the checks a write must pass (req-mcp-configuration).

Both fields are required and have no default. ``tools`` names the registered ``tap_ai`` tools this install
exposes over MCP; ``allowed_origins`` names the browser origins allowed to call the route (an empty list allows
none). :func:`schema_errors` is the structural check made on every read; :func:`validate_configuration` adds the
registry checks made when a configuration is written: an unknown tool name, or a tool whose class is not
``read`` (``req-ai-readonly-v0``), is refused, naming it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

import jsonschema

#: ``scheme://host[:port]``, no path, query or fragment.
ORIGIN_PATTERN: Final = r"^[A-Za-z][A-Za-z0-9+.-]*://[^/?#\s]+$"

REQUIRED_FIELDS: Final[tuple[str, ...]] = ("tools", "allowed_origins")

CONFIG_SCHEMA: Final[dict[str, Any]] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": list(REQUIRED_FIELDS),
    "properties": {
        "tools": {
            "type": "array",
            "description": "The registered tap_ai tool names this install exposes over MCP. Required; no default.",
            "items": {"type": "string", "minLength": 1, "description": "A registered tap_ai tool name."},
        },
        "allowed_origins": {
            "type": "array",
            "description": (
                "Browser origins allowed to call the route. Empty allows no browser origin. A defence against "
                "DNS rebinding and cross-origin browser calls only; it does not approve agents. Required; no default."
            ),
            "items": {
                "type": "string",
                "pattern": ORIGIN_PATTERN,
                "description": "An origin, scheme://host[:port], with no path.",
            },
        },
    },
}


def schema_errors(data: Any) -> list[str]:
    """Every way ``data`` fails :data:`CONFIG_SCHEMA`, as messages; empty when it conforms."""
    validator = jsonschema.Draft202012Validator(CONFIG_SCHEMA)
    return [
        f"{'/'.join(str(p) for p in error.absolute_path) or '(root)'}: {error.message}"
        for error in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    ]


def missing_fields(data: Any) -> list[str]:
    """The required fields ``data`` lacks (every one, when it is not an object)."""
    if not isinstance(data, Mapping):
        return list(REQUIRED_FIELDS)
    return [name for name in REQUIRED_FIELDS if name not in data]


def registry_errors(tools: Any) -> list[str]:
    """Each configured tool name the registry does not hold, or holds as a non-``read`` tool."""
    from tap_ai import registry

    if not isinstance(tools, list):
        return []
    held = {tool.name: tool for tool in registry.all_tools()}
    problems: list[str] = []
    for name in tools:
        if not isinstance(name, str):
            continue
        tool = held.get(name)
        if tool is None:
            problems.append(f"tools names {name!r}, which tap_ai's registry does not hold")
        elif tool.tool_class is not registry.ToolClass.READ:
            problems.append(
                f"tools names {name!r}, a {tool.tool_class.value!r}-class tool; only read tools may be exposed "
                "while req-ai-readonly-v0 stands"
            )
    return problems


def validate_configuration(data: Any) -> list[str]:
    """Every reason a write of ``data`` must be refused; empty when it may be saved.

    This is the write-time check (req-mcp-configuration-2, -5). The write path itself is tap_api's
    RunConfiguration (tap-api Q7), which is not merged; it is expected to call this and save nothing while any
    problem remains.
    """
    problems = schema_errors(data)
    if isinstance(data, Mapping):
        problems.extend(registry_errors(data.get("tools")))
    return problems
