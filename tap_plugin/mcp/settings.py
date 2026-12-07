"""The route's live operator settings, read on every request (req-mcp-configuration).

:func:`current_settings` is the one reader. The settings are the one live ``RunConfiguration`` that CONFIGURES
the ``mcp`` Receiver node, read through core's :func:`tap_cares.receivers.nodes.route_settings` on each call,
with no cache, so an edit takes effect on the next request (req-mcp-configuration-3). Core validates the stored
settings against :data:`tap_plugin.mcp.configuration.CONFIG_SCHEMA` (declared by
:class:`~tap_plugin.mcp.configuration.RouteSettings`) on that read, and answers ``None`` when there is no node,
not exactly one live configuration, settings that fail the schema, or any read fault. The route then answers
exactly as the switch-off answer (``404``) before dispatch (req-mcp-configuration-4). Nothing here falls back to
an empty or default list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

#: The app label of this plugin's ``tap_api`` mount, ``/api/mcp/``, and so of its Receiver node.
API_LABEL: Final = "mcp"


@dataclass(frozen=True)
class Settings:
    """The validated operator settings for one request."""

    tools: tuple[str, ...]
    allowed_origins: tuple[str, ...]


def current_settings() -> Settings | None:
    """The settings for this request, or ``None`` when core reads no valid configuration for the route."""
    from tap_cares.receivers.nodes import route_settings

    raw = route_settings(API_LABEL)
    if raw is None:
        return None
    return Settings(tools=tuple(raw["tools"]), allowed_origins=tuple(raw["allowed_origins"]))
