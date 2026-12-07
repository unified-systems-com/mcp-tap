"""What the route sends back: one HTTP reply per POST, its JSON-RPC body built here (req-mcp-protocol).

A :class:`Reply` is a status, an optional JSON body and any extra headers. :class:`RpcError` is a JSON-RPC
error on its way to becoming one. No reply carries ``text/event-stream``, an ``Mcp-Session-Id`` or any
``Access-Control-*`` header (req-mcp-protocol-4, req-mcp-route-3).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from django.http import HttpResponse
from mcp_types.jsonrpc import JSONRPC_VERSION

RequestId = int | str | None


@dataclass(frozen=True)
class Reply:
    """One HTTP reply: status, JSON body (``None`` for none) and extra headers."""

    status: int
    body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)

    def to_response(self) -> HttpResponse:
        if self.body is None:
            response = HttpResponse(status=self.status)
        else:
            response = HttpResponse(
                json.dumps(self.body, separators=(",", ":"), ensure_ascii=True, allow_nan=False),
                status=self.status,
                content_type="application/json",
            )
        for name, value in self.headers.items():
            response[name] = value
        return response


class RpcError(Exception):
    """A JSON-RPC error answer, with the HTTP status and headers it travels with."""

    def __init__(
        self,
        code: int,
        message: str,
        *,
        status: int = 200,
        data: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.data = data
        self.headers = dict(headers or {})

    def reply(self, request_id: RequestId) -> Reply:
        return Reply(self.status, error_body(request_id, self.code, self.message, self.data), self.headers)


def error_body(request_id: RequestId, code: int, message: str, data: Any = None) -> dict[str, Any]:
    """A JSON-RPC error envelope; ``data`` is omitted when ``None``."""
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "error": error}


def result_body(request_id: RequestId, result: dict[str, Any]) -> dict[str, Any]:
    """A JSON-RPC result envelope."""
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}
