"""The route's live operator settings, read on every request (req-mcp-configuration).

:func:`current_settings` is the one reader. It returns ``None`` when there is no configuration or the stored one
fails :data:`tap_plugin.mcp.configuration.CONFIG_SCHEMA`; the route then answers exactly as the switch-off
answer (``404``). It never falls back to an empty or default list.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tap_plugin.mcp import configuration


@dataclass(frozen=True)
class Settings:
    """The validated operator settings for one request."""

    tools: tuple[str, ...]
    allowed_origins: tuple[str, ...]


def stored_configuration() -> Mapping[str, Any] | None:
    """The raw stored configuration, or ``None`` when none is saved.

    STUB until tap-api Q7 lands (``req-tap-api-route-switch-5``): the configuration will be the
    ``RunConfiguration`` whose ``CONFIGURES`` edge points at the ``mcp`` Receiver node that ``tap_api`` keeps for
    the ``/api/mcp/`` mount, read live here on each call, with no cache. Until that storage exists there is
    nothing to read, so this answers ``None`` and the route fails closed (``404``) and its preflight refuses.
    Tests replace this function.
    """
    return None


def current_settings() -> Settings | None:
    """The settings for this request, or ``None`` when none are saved or the saved ones fail the schema."""
    raw = stored_configuration()
    if raw is None or configuration.schema_errors(raw):
        return None
    return Settings(tools=tuple(raw["tools"]), allowed_origins=tuple(raw["allowed_origins"]))
