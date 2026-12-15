"""The route: ``POST /api/mcp/``, the root of the app's ``tap_api`` mount (req-mcp-route).

``tap_api`` mounts :data:`router` at ``/api/mcp/`` (contract #2, M1). Its one operation accepts an OAuth
bearer credential TAP issued, or an upstream identity provider's signed JWT (core's ``idp_jwt`` kind,
req-tap-auth-idp-jwt: Teleport MCP access forwards its cluster's ID token), so a session cookie never reaches it and no CSRF check applies; ``tap_auth``'s credential
middleware has resolved the token before the operation runs, and this module never reads it.

The checks run in the spec's order, the first that fails answering (req-mcp-protocol):

1. the route switch, ``404`` (``tap_api``'s, through ``Accepts``);
2. the HTTP method, ``405`` (Ninja's: only ``POST`` is routed, ``OPTIONS`` included);
3. the credential, ``401`` (``tap_auth``'s ``Accepts``);
4. the configuration, ``404``, answered exactly as the switch-off answer (req-mcp-configuration-4);
5. the bound ceiling: a context with no ``scope_ceiling`` is a wiring fault, ``500`` with no detail, never
   "unlimited" (req-mcp-tools-7);
6. ``Origin``, ``403`` (req-mcp-transport-checks);
7. the body size, ``413`` when ``request.body`` is read over the site-wide limit (req-mcp-body-limit);
8. then :func:`tap_plugin.mcp.protocol.handle`: parse, revision, 2026-07-28 headers, dispatch.

The route writes no log record of its own (req-mcp-audit-2), and sends no CORS header (req-mcp-route-3).
"""

from __future__ import annotations

from django.core.exceptions import RequestDataTooBig
from django.http import Http404, HttpRequest, HttpResponse
from mcp_types.jsonrpc import INTERNAL_ERROR
from ninja import Router
from tap_plugin.mcp import protocol, settings, transport
from tap_plugin.mcp.replies import Reply, error_body

from tap_auth.ninja_auth import Accepts
from tap_grid.caller_context import get_caller_context

router = Router(auth=Accepts("oauth_bearer", "idp_jwt"))


@router.post("", include_in_schema=False)
def mcp(request: HttpRequest) -> HttpResponse:
    """Answer one MCP message with one reply. The body is read here: JSON-RPC sends every method to one URL."""
    configured = settings.current_settings()
    if configured is None:
        raise Http404
    caller = get_caller_context()
    if caller is None or caller.scope_ceiling is None:
        return HttpResponse(status=500)
    if not transport.origin_allowed(request, configured.allowed_origins):
        return HttpResponse(status=403)
    try:
        body = request.body
    except RequestDataTooBig:
        return HttpResponse(status=413)
    try:
        reply = protocol.handle(request, body, caller=caller, configured=configured.tools)
    except Exception:  # noqa: BLE001 - a server fault answers a bare JSON-RPC internal error, never a traceback
        # protocol.handle answers every fault after parsing itself, with the request's id; one reaching here came
        # before the id was known, so the id is null, as JSON-RPC 2.0 allows only then (req-mcp-protocol-8).
        reply = Reply(200, error_body(None, INTERNAL_ERROR, "Internal error"))
    return reply.to_response()
