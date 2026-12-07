"""Origin and header checks (req-mcp-transport-checks)."""

from __future__ import annotations

from typing import Any

import pytest
from mcp_types.jsonrpc import HEADER_MISMATCH
from tap_plugin.mcp.tests.support import DESCRIBE, ECHO, Ran, call_route, message, payload

pytestmark = pytest.mark.django_db


@pytest.mark.spec("req-mcp-transport-checks-1")
def test_unlisted_origin_refused_absent_origin_served(reader: Any, route_config: Any, ran: Ran) -> None:
    route_config.value = {"tools": [ECHO], "allowed_origins": []}
    body, headers = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    refused = call_route(body=body, user=reader, headers={**headers, "Origin": "https://evil.example"})
    assert refused.status_code == 403
    assert refused.content == b""
    assert ran.names == []
    served = call_route(body=body, user=reader, headers=headers)
    assert served.status_code == 200
    assert ran.names == [ECHO]


@pytest.mark.spec("req-mcp-transport-checks-2")
def test_listed_origin_served(reader: Any, route_config: Any) -> None:
    route_config.value = {"tools": [DESCRIBE], "allowed_origins": ["https://app.example"]}
    body, headers = message("tools/list")
    response = call_route(body=body, user=reader, headers={**headers, "Origin": "https://app.example"})
    assert response.status_code == 200
    assert [t["name"] for t in payload(response)["result"]["tools"]] == [DESCRIBE]


@pytest.mark.spec("req-mcp-transport-checks-3")
class TestHeadersAgree:
    def test_method_header_disagreeing_is_refused(self, reader: Any, route_config: Any, ran: Ran) -> None:
        route_config.value = {"tools": [ECHO], "allowed_origins": []}
        body, headers = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        headers["Mcp-Method"] = "tools/list"
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert payload(response)["error"]["code"] == HEADER_MISMATCH
        assert ran.names == []

    def test_name_header_disagreeing_is_refused(self, reader: Any, route_config: Any, ran: Ran) -> None:
        route_config.value = {"tools": [ECHO], "allowed_origins": []}
        body, headers = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        headers["Mcp-Name"] = DESCRIBE
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert payload(response)["error"]["code"] == HEADER_MISMATCH
        assert ran.names == []

    def test_agreeing_headers_are_served(self, reader: Any, route_config: Any, ran: Ran) -> None:
        route_config.value = {"tools": [ECHO], "allowed_origins": []}
        body, headers = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 200
        assert ran.names == [ECHO]
