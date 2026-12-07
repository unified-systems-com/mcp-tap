"""TAP MCP plugin AppConfig.

``name`` is derived from this module's package path and ``label`` / ``verbose_name`` come from tap-plugin.toml
(slug / name); nothing is authored here (req-tap-plugin-manifest-v0-scaffold).

The three hooks core reads for a switched ``tap_api`` mount (contract #2; ``req-tap-api-router-hook``,
``req-tap-api-route-switch``, ``req-tap-api-route-switch-5``): :meth:`McpConfig.get_api_router` hands over the
one router, mounted at ``/api/mcp/``; :meth:`McpConfig.api_route_settings` declares the route's settings, whose
one live configuration CONFIGURES the ``mcp`` Receiver node; and :meth:`McpConfig.api_route_preflight` names
every reason ``manage.py api_route on mcp`` must refuse.
"""

from __future__ import annotations

from typing import Any

from tap_plugins.base import TapPluginConfig


class McpConfig(TapPluginConfig):
    def get_api_router(self) -> Any:
        from tap_plugin.mcp.api import router

        return router

    def api_route_settings(self) -> type:
        """The route's settings declaration: ``tools`` and ``allowed_origins``, schema version 1 (req-mcp-configuration)."""
        from tap_plugin.mcp.configuration import RouteSettings

        return RouteSettings

    def api_route_preflight(self) -> list[str]:
        """The problems that keep the route off: no valid configuration, a tool it may not expose, or unset bounds.

        Covers req-mcp-configuration-1 and req-mcp-tools-4 (``TAP_AI_BOUNDS``). The configuration is read as the
        route reads it, through core's ``route_settings``, which answers ``None`` alike for no configuration and
        for one that fails the schema (a missing field included). Core's write path refuses a configuration
        missing either field, naming it, so the refusal here names both required fields rather than guessing
        which one a configuration edited by another path lacks.
        """
        from django.core.exceptions import ImproperlyConfigured
        from tap_plugin.mcp import configuration, settings

        from tap_ai import bounds

        problems: list[str] = []
        configured = settings.current_settings()
        if configured is None:
            required = " and ".join(repr(name) for name in configuration.REQUIRED_FIELDS)
            problems.append(
                "no valid run configuration configures the mcp route; save one with "
                f"{required} (none is saved, or the saved one fails the schema)"
            )
        else:
            problems.extend(configuration.registry_errors(list(configured.tools)))
        try:
            unset = bounds.missing()
        except ImproperlyConfigured as exc:
            problems.append(f"TAP_AI_BOUNDS is invalid: {exc}")
        else:
            if unset:
                problems.append(f"TAP_AI_BOUNDS is unset or incomplete; not set: {', '.join(unset)}")
        return problems
