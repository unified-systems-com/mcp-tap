"""A test URLconf: the plugin's router mounted at ``/api/mcp/`` by ``tap_api``'s own code (contract #2, M1, M6).

``tap_api``'s mount pipeline (``resolve_mounts``, ``new_api``, ``mount_routers``) builds this, so the mount-time
refusals (M3), the ``CredentialRefused`` handler (M6) and the mount prefix are the real ones. The only stand-in
is the app: a namespace carrying :class:`~tap_plugin.mcp.apps.McpConfig`'s two hooks, because the plugin is not
in ``INSTALLED_APPS`` when its suite runs against a core checkout.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.urls import path
from tap_plugin.mcp.api import router
from tap_plugin.mcp.apps import McpConfig

from tap_api.api import mount_routers, new_api, register_mounts
from tap_api.mounts import resolve_mounts

APP = SimpleNamespace(
    label="mcp",
    name="tap_plugin.mcp",
    verbose_name="TAP MCP",
    get_api_router=lambda: router,
    # The preflight reads no instance state, so the unbound method is called with no instance.
    api_route_preflight=lambda: McpConfig.api_route_preflight(None),  # type: ignore[arg-type]
)
MOUNTS = resolve_mounts([APP])

api = new_api("mcp-plugin-tests")
mount_routers(api, MOUNTS)


def register() -> None:
    """Register ``/api/mcp/`` with ``tap_auth``, as ``tap_api`` does at start-up (after a test reset the registry)."""
    register_mounts(MOUNTS)


urlpatterns = [path("api/", api.urls)]
