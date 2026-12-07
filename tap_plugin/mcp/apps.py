"""TAP MCP plugin AppConfig.

``name`` is derived from this module's package path and ``label`` / ``verbose_name`` come from tap-plugin.toml
(slug / name); nothing is authored here (req-tap-plugin-manifest-v0-scaffold).

The two ``tap_api`` hooks (contract #2; ``req-tap-api-router-hook``, ``req-tap-api-route-switch``):
:meth:`McpConfig.get_api_router` hands over the one router, mounted at ``/api/mcp/``, and
:meth:`McpConfig.api_route_preflight` names every reason ``manage.py api_route on mcp`` must refuse.
"""

from __future__ import annotations

from typing import Any

from tap_plugins.base import TapPluginConfig


class McpConfig(TapPluginConfig):
    def get_api_router(self) -> Any:
        from tap_plugin.mcp.api import router

        return router

    def api_route_preflight(self) -> list[str]:
        """The problems that keep the route off: a missing or incomplete configuration, or unset bounds.

        Covers req-mcp-configuration-1 (each missing field named) and req-mcp-tools-4 (``TAP_AI_BOUNDS``).
        """
        from django.core.exceptions import ImproperlyConfigured
        from tap_plugin.mcp import configuration, settings

        from tap_ai import bounds

        problems: list[str] = []
        raw = settings.stored_configuration()
        if raw is None:
            problems.append("no run configuration configures the mcp route; save one with tools and allowed_origins")
        else:
            missing = configuration.missing_fields(raw)
            problems.extend(f"the mcp run configuration has no {name!r}" for name in missing)
            if not missing:
                problems.extend(configuration.validate_configuration(raw))
        try:
            unset = bounds.missing()
        except ImproperlyConfigured as exc:
            problems.append(f"TAP_AI_BOUNDS is invalid: {exc}")
        else:
            if unset:
                problems.append(f"TAP_AI_BOUNDS is unset or incomplete; not set: {', '.join(unset)}")
        return problems
