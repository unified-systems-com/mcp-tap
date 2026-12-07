"""The route's own transport checks, made before JSON-RPC dispatch (req-mcp-transport-checks).

:func:`origin_allowed` runs before the body is read. :func:`header_mismatch` runs after the revision is chosen,
for a 2026-07-28 message only: ``MCP-Protocol-Version``, ``Mcp-Method`` and, for ``tools/call``, ``Mcp-Name``
are required on every message, notifications included, and must agree with the body. No header value is ever
logged or echoed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.http import HttpRequest

PROTOCOL_VERSION_HEADER = "MCP-Protocol-Version"
METHOD_HEADER = "Mcp-Method"
NAME_HEADER = "Mcp-Name"


def origin_allowed(request: HttpRequest, allowed: tuple[str, ...]) -> bool:
    """Whether the request may proceed: no ``Origin`` header, or one exactly in ``allowed``."""
    origin = request.headers.get("Origin")
    return origin is None or origin in allowed


def header_mismatch(
    request: HttpRequest, *, revision: str, method: str, params: Mapping[str, Any] | None
) -> str | None:
    """Why a 2026-07-28 message's headers fail, or ``None`` when they are present and agree with the body.

    The reason names the header, never its value.
    """
    if request.headers.get(PROTOCOL_VERSION_HEADER) != revision:
        return f"the {PROTOCOL_VERSION_HEADER} header is missing or does not match the request's protocol version"
    if request.headers.get(METHOD_HEADER) != method:
        return f"the {METHOD_HEADER} header is missing or does not match the request's method"
    if method == "tools/call":
        name = params.get("name") if isinstance(params, Mapping) else None
        if not isinstance(name, str) or request.headers.get(NAME_HEADER) != name:
            return f"the {NAME_HEADER} header is missing or does not match the request's tool name"
    return None
