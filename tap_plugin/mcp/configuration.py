"""The route's operator settings: their schema, its declaration, and the registry checks (req-mcp-configuration).

Both fields are required and have no default. ``tools`` names the registered ``tap_ai`` tools this install
exposes over MCP; ``allowed_origins`` names the browser origins allowed to call the route (an empty list allows
none).

:class:`RouteSettings` is the collector-style declaration ``McpConfig.api_route_settings()`` hands core
(``req-tap-api-route-switch-5``). Core checks it at boot (``tap_cares.run_configuration.check_declaration``),
validates every write of the ``mcp`` RunConfiguration against :data:`CONFIG_SCHEMA`, and validates it again on
every read (``tap_cares.receivers.nodes.route_settings``). :func:`schema_errors` is the same structural check,
for this plugin's own diagnostics. :func:`validate_configuration` adds the registry checks: an unknown tool
name, or a tool whose class is not ``read`` (``req-ai-readonly-v0``), is named. ``api_route on mcp`` refuses
on them through the preflight. Refusing them when the configuration is written (req-mcp-configuration-2, -5)
is deferred by owner ruling Q-V; until then the per-request recheck (req-mcp-configuration-6) is the guard.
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
    "$id": "https://unified-systems-com.github.io/mcp-tap/schemas/mcp_route_settings.schema.json",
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


class RouteSettings:
    """The ``/api/mcp/`` route's settings declaration, as ``McpConfig.api_route_settings()`` returns it.

    Collector-style (``tap_cares.run_configuration.check_declaration``): the schema and its version. Version 1
    has no earlier version to carry forward, so it declares no ``CONFIG_MIGRATIONS``.
    """

    CONFIG_SCHEMA: Final = CONFIG_SCHEMA
    CONFIG_SCHEMA_VERSION: Final = 1


def schema_errors(data: Any) -> list[str]:
    """Every way ``data`` fails :data:`CONFIG_SCHEMA`, as messages; empty when it conforms."""
    validator = jsonschema.Draft202012Validator(CONFIG_SCHEMA)
    return [
        f"{'/'.join(str(p) for p in error.absolute_path) or '(root)'}: {error.message}"
        for error in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    ]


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
    """Every reason ``data`` must not serve: its schema failures, then each unknown or non-``read`` tool named.

    ``api_route on mcp`` refuses on any of them (the preflight). It is not yet called when the configuration is
    written: req-mcp-configuration-2 and -5 are deferred by owner ruling Q-V.
    """
    problems = schema_errors(data)
    if isinstance(data, Mapping):
        problems.extend(registry_errors(data.get("tools")))
    return problems
