"""MCP over one JSON reply per POST: parsing, revision selection, header checks and dispatch (req-mcp-protocol).

Two revisions are served, 2026-07-28 and 2025-11-25 (owner ruling Q6c). Messages are typed and validated with
``mcp-types``; the dispatch is written here (Q6). The response matrix in the spec is the whole contract.
:func:`handle` runs the checks after the body is read, in the spec's order: parse (``400``), revision
selection, the 2026-07-28 headers, then dispatch. The route's earlier checks (switch, method, credential,
configuration, ceiling, ``Origin``, body size) are in :mod:`tap_plugin.mcp.api`.

Revision selection, first match wins (req-mcp-protocol-7):

1. ``params._meta["io.modelcontextprotocol/protocolVersion"]`` present: 2026-07-28 is served and its headers are
   checked against it; any other value is ``UnsupportedProtocolVersion``.
2. otherwise ``initialize`` is the 2025-11-25 handshake, whatever it offers (req-mcp-protocol-5).
3. otherwise the ``MCP-Protocol-Version`` header: 2025-11-25 is served; 2026-07-28 with no ``_meta`` is
   ``HeaderMismatch``; absent (meaning 2025-03-26) or any other value is ``UnsupportedProtocolVersion``.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

from django.http import HttpRequest
from mcp_types import PROTOCOL_VERSION_META_KEY, SERVER_INFO_META_KEY
from mcp_types.jsonrpc import (
    HEADER_MISMATCH,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    UNSUPPORTED_PROTOCOL_VERSION,
)
from mcp_types.methods import (
    serialize_server_result,
    validate_client_notification,
    validate_client_request,
)
from pydantic import ValidationError
from tap_plugin.mcp import tools, transport
from tap_plugin.mcp.replies import Reply, RequestId, RpcError, error_body, result_body

from tap_grid.caller_context import CallerContext

MODERN: Final = "2026-07-28"
LEGACY: Final = "2025-11-25"
SERVED_REVISIONS: Final[tuple[str, ...]] = (LEGACY, MODERN)
#: What a 2025-11-25 request with no ``MCP-Protocol-Version`` header means, per that revision's transport.
HEADERLESS_REVISION: Final = "2025-03-26"

SERVED_REQUESTS: Final[Mapping[str, frozenset[str]]] = {
    MODERN: frozenset({"server/discover", "tools/list", "tools/call"}),
    LEGACY: frozenset({"initialize", "ping", "tools/list", "tools/call"}),
}
#: Notifications acknowledged after validation. Any other notification, with its revision's headers agreeing, is
#: accepted with 202 and ignored.
SERVED_NOTIFICATIONS: Final[Mapping[str, frozenset[str]]] = {
    MODERN: frozenset(),
    LEGACY: frozenset({"notifications/initialized"}),
}

SERVER_NAME: Final = "tap-mcp"
SERVER_TITLE: Final = "TAP MCP"
#: 2026-07-28's required caching hints. Results are per caller and the settings are read live, so no reply may
#: be shared across authorization contexts or reused.
CACHE_SCOPE: Final = "private"
TTL_MS: Final = 0


@cache
def server_version() -> str:
    """The plugin's version, from its manifest's ``plugin_version``."""
    with (Path(__file__).resolve().parent / "tap-plugin.toml").open("rb") as fh:
        return str(tomllib.load(fh)["plugin_version"])


def server_info() -> dict[str, str]:
    return {"name": SERVER_NAME, "title": SERVER_TITLE, "version": server_version()}


@dataclass(frozen=True)
class Message:
    """One parsed JSON-RPC request (``is_request``) or notification."""

    method: str
    params: dict[str, Any] | None
    request_id: RequestId
    is_request: bool


def _unsupported(requested: str, request_id: RequestId) -> Reply:
    return Reply(
        400,
        error_body(
            request_id,
            UNSUPPORTED_PROTOCOL_VERSION,
            "Unsupported protocol version",
            {"supported": list(SERVED_REVISIONS), "requested": requested},
        ),
    )


def _parse(body: bytes) -> Message | Reply:
    """One JSON-RPC request or notification, or the ``400`` reply for anything else (``id`` null)."""
    try:
        data = json.loads(body)
    except ValueError:
        return Reply(400, error_body(None, PARSE_ERROR, "Parse error: the body is not JSON"))
    if isinstance(data, list):
        return Reply(400, error_body(None, INVALID_REQUEST, "Invalid request: a batch is not served; send one message"))
    if not isinstance(data, dict) or data.get("jsonrpc") != "2.0" or not isinstance(data.get("method"), str):
        return Reply(
            400, error_body(None, INVALID_REQUEST, "Invalid request: not one JSON-RPC request or notification")
        )
    params = data.get("params")
    if params is not None and not isinstance(params, dict):
        return Reply(400, error_body(None, INVALID_REQUEST, "Invalid request: params must be an object"))
    if "id" in data:
        request_id = data["id"]
        if isinstance(request_id, bool) or not isinstance(request_id, int | str):
            return Reply(400, error_body(None, INVALID_REQUEST, "Invalid request: id must be a string or an integer"))
        return Message(data["method"], params, request_id, is_request=True)
    return Message(data["method"], params, None, is_request=False)


def _meta_revision(params: dict[str, Any] | None) -> Any:
    """The value of ``params._meta[protocolVersion]``, or ``None`` when absent."""
    if not isinstance(params, dict):
        return None
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        return None
    return meta.get(PROTOCOL_VERSION_META_KEY)


def _select_revision(request: HttpRequest, message: Message) -> str | Reply:
    """The message's revision, or the ``400`` that refuses it (req-mcp-protocol-7)."""
    meta = _meta_revision(message.params)
    if meta is not None:
        if meta == MODERN:
            return MODERN
        return _unsupported(meta if isinstance(meta, str) else json.dumps(meta), message.request_id)
    if message.is_request and message.method == "initialize":
        return LEGACY
    header = request.headers.get(transport.PROTOCOL_VERSION_HEADER)
    if header == LEGACY:
        return LEGACY
    if header == MODERN:
        return Reply(
            400,
            error_body(
                message.request_id,
                HEADER_MISMATCH,
                "Header mismatch: the MCP-Protocol-Version header names 2026-07-28, and the body carries no "
                "protocol version in _meta",
            ),
        )
    return _unsupported(HEADERLESS_REVISION if header is None else header, message.request_id)


def handle(request: HttpRequest, body: bytes, *, caller: CallerContext, configured: tuple[str, ...]) -> Reply:
    """Answer one POST body with exactly one reply.

    A server fault after parsing (a tool handler raising anything the registry does not type, say) is answered
    ``200`` with JSON-RPC ``-32603`` and the request's own ``id``, with no detail and no traceback
    (req-mcp-protocol-8). Only a fault before the ``id`` is known is answered with a null ``id``, by the route.
    """
    parsed = _parse(body)
    if isinstance(parsed, Reply):
        return parsed
    try:
        return _answer(request, parsed, caller=caller, configured=configured)
    except Exception:  # noqa: BLE001 - a server fault answers a bare JSON-RPC internal error, never a traceback
        if not parsed.is_request:
            return Reply(202)  # a notification gets no JSON-RPC answer, a faulted one included
        return _fault(parsed)


def _answer(request: HttpRequest, message: Message, *, caller: CallerContext, configured: tuple[str, ...]) -> Reply:
    """Answer one parsed message: revision, 2026-07-28 headers, validation, dispatch."""
    revision = _select_revision(request, message)
    if isinstance(revision, Reply):
        return revision
    if revision == MODERN:
        mismatch = transport.header_mismatch(request, revision=MODERN, method=message.method, params=message.params)
        if mismatch is not None:
            return Reply(400, error_body(message.request_id, HEADER_MISMATCH, f"Header mismatch: {mismatch}"))

    if not message.is_request:
        # A notification gets no JSON-RPC answer. notifications/initialized is acknowledged; any other notification,
        # in either revision, is accepted and ignored: nothing runs.
        if message.method in SERVED_NOTIFICATIONS[revision]:
            try:
                validate_client_notification(message.method, revision, message.params)
            except ValidationError:
                return Reply(200, error_body(None, INVALID_PARAMS, "Invalid params"))
        return Reply(202)

    if message.method not in SERVED_REQUESTS[revision]:
        status = 404 if revision == MODERN else 200
        return Reply(
            status, error_body(message.request_id, METHOD_NOT_FOUND, f"Method not found in protocol {revision}")
        )
    try:
        validate_client_request(message.method, revision, message.params)
    except ValidationError as exc:
        return Reply(
            200, error_body(message.request_id, INVALID_PARAMS, f"Invalid params: {exc.error_count()} error(s)")
        )

    try:
        result = _dispatch(request, message, revision, caller=caller, configured=configured)
    except RpcError as exc:
        return exc.reply(message.request_id)
    return _send(message, revision, result)


def _dispatch(
    request: HttpRequest, message: Message, revision: str, *, caller: CallerContext, configured: tuple[str, ...]
) -> dict[str, Any]:
    """The method's result data, before it is checked against the revision's server schema."""
    params = message.params or {}
    if message.method == "initialize":
        return {"protocolVersion": LEGACY, "capabilities": {"tools": {}}, "serverInfo": server_info()}
    if message.method == "ping":
        return {}
    if message.method == "server/discover":
        return {"supportedVersions": list(SERVED_REVISIONS), "capabilities": {"tools": {}}}
    if message.method == "tools/list":
        return {"tools": tools.list_tools(caller, configured)}
    # tools/call: params were validated by mcp-types, so name is a string and arguments an object or absent.
    credential = getattr(request, "tap_credential", None)
    return tools.call_tool(
        caller,
        configured,
        params["name"],
        params.get("arguments") or {},
        client=credential.client_id if credential is not None else "",
    )


def _fault(message: Message) -> Reply:
    """A server fault, answered as the request it belongs to: the parsed ``id``, no detail (req-mcp-protocol-8)."""
    return Reply(200, error_body(message.request_id, INTERNAL_ERROR, "Internal error"))


def _internal(message: Message) -> Reply:
    return Reply(200, error_body(message.request_id, INTERNAL_ERROR, "Internal error: the result failed its schema"))


def _send(message: Message, revision: str, result: dict[str, Any]) -> Reply:
    """Stamp the revision's required fields, validate against its server schema, and build the reply.

    A result that fails its schema is a server bug: answered ``-32603`` with no tool output (req-mcp-protocol-6).
    """
    if revision == MODERN:
        result = {**result, "resultType": "complete", "_meta": {SERVER_INFO_META_KEY: server_info()}}
        if message.method in ("server/discover", "tools/list"):
            result = {**result, "cacheScope": CACHE_SCOPE, "ttlMs": TTL_MS}
    try:
        checked = serialize_server_result(message.method, revision, result)
    except ValidationError, KeyError, ValueError:
        return _internal(message)
    if message.method == "tools/call" and "content" not in checked:
        # 2026-07-28 types tools/call as CallToolResult | InputRequiredResult, and the second accepts any
        # resultType, so a call result missing its content validates as it and dumps with everything but
        # resultType dropped (mcp-types 2.3.0, observed 2026-12-06). The route never asks for input, so a call
        # result without content is always a server bug.
        return _internal(message)
    return Reply(200, result_body(message.request_id, checked))
