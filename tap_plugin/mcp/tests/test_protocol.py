"""Two revisions, one reply: the response matrix, revision precedence and outgoing validation (req-mcp-protocol)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from mcp_types.jsonrpc import (
    HEADER_MISMATCH,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    UNSUPPORTED_PROTOCOL_VERSION,
)
from mcp_types.methods import validate_server_result
from tap_plugin.mcp import protocol
from tap_plugin.mcp.protocol import LEGACY, MODERN
from tap_plugin.mcp.tests.support import DESCRIBE, call_route, message, payload, rpc

pytestmark = pytest.mark.django_db

BOTH = pytest.mark.parametrize("revision", [MODERN, LEGACY])


def _error_code(response: Any) -> int:
    return payload(response)["error"]["code"]


def _assert_no_stream(response: Any) -> None:
    assert "text/event-stream" not in response.get("Content-Type", "")
    assert not response.has_header("Mcp-Session-Id")
    assert not any(name.lower().startswith("access-control-") for name in response.headers)


@pytest.mark.spec("req-mcp-protocol-1")
def test_modern_discover_needs_no_handshake(reader: Any) -> None:
    response = rpc(reader, "server/discover")
    assert response.status_code == 200
    result = payload(response)["result"]
    assert result["capabilities"]["tools"] == {}
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == protocol.SERVER_NAME
    assert set(result["supportedVersions"]) == {LEGACY, MODERN}
    assert result["resultType"] == "complete"
    # tools/list and tools/call with no prior handshake
    assert rpc(reader, "tools/list").status_code == 200
    called = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}})
    assert called.status_code == 200
    assert "result" in payload(called)


@pytest.mark.spec("req-mcp-protocol-2")
def test_legacy_handshake_then_tools(reader: Any) -> None:
    init = rpc(
        reader,
        "initialize",
        {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
        revision=LEGACY,
    )
    assert init.status_code == 200
    assert payload(init)["result"]["protocolVersion"] == LEGACY
    done = rpc(reader, "notifications/initialized", revision=LEGACY, notification=True)
    assert done.status_code == 202
    assert done.content == b""
    ping = rpc(reader, "ping", revision=LEGACY)
    assert payload(ping)["result"] == {}
    assert rpc(reader, "tools/list", revision=LEGACY).status_code == 200
    called = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}}, revision=LEGACY)
    assert called.status_code == 200
    assert "result" in payload(called)


@pytest.mark.spec("req-mcp-protocol-5")
@pytest.mark.parametrize("offered", [LEGACY, "2024-11-05", "2099-01-01"])
def test_headerless_initialize_is_answered_2025_11_25(reader: Any, offered: str) -> None:
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": offered, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
        }
    )
    response = call_route(body=body, user=reader)
    assert response.status_code == 200
    assert payload(response)["result"]["protocolVersion"] == LEGACY


class TestTheMatrix:
    """req-mcp-protocol-3: one test per row of the matrix, for each revision the row names.

    The credential (401), switch and configuration (404), method (405), ceiling (500), body (413) and Origin
    (403) rows are in test_route.py, test_configuration.py, test_tools.py, test_limits_and_records.py and
    test_transport.py; the tools rows (ai.delegate, step-up, ran-and-failed) are in test_tools.py.
    """

    pytestmark = pytest.mark.spec("req-mcp-protocol-3")

    def test_unparseable_is_parse_error(self, reader: Any) -> None:
        response = call_route(body=b"{not json", user=reader)
        assert response.status_code == 400
        assert payload(response)["id"] is None
        assert _error_code(response) == PARSE_ERROR

    def test_batch_is_one_invalid_request(self, reader: Any) -> None:
        one, _ = message("tools/list")
        response = call_route(body=f"[{one},{one}]", user=reader)
        assert response.status_code == 400
        body = payload(response)
        assert isinstance(body, dict)
        assert body["id"] is None
        assert body["error"]["code"] == INVALID_REQUEST

    @pytest.mark.parametrize(
        "raw",
        [
            '"just a string"',
            '{"jsonrpc": "1.0", "id": 1, "method": "tools/list"}',
            '{"jsonrpc": "2.0", "id": 1, "result": {}}',
            '{"jsonrpc": "2.0", "id": true, "method": "tools/list"}',
            '{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": [1]}',
        ],
    )
    def test_not_one_message_is_invalid_request(self, reader: Any, raw: str) -> None:
        response = call_route(body=raw, user=reader)
        assert response.status_code == 400
        assert payload(response)["id"] is None
        assert _error_code(response) == INVALID_REQUEST

    @pytest.mark.parametrize("drop", ["MCP-Protocol-Version", "Mcp-Method"])
    def test_modern_missing_header_is_header_mismatch(self, reader: Any, drop: str) -> None:
        body, headers = message("tools/list")
        del headers[drop]
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert _error_code(response) == HEADER_MISMATCH

    def test_modern_missing_name_header_is_header_mismatch(self, reader: Any) -> None:
        body, headers = message("tools/call", {"name": DESCRIBE, "arguments": {}})
        del headers["Mcp-Name"]
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert _error_code(response) == HEADER_MISMATCH

    def test_modern_notification_is_accepted_and_ignored(self, reader: Any) -> None:
        response = rpc(reader, "notifications/cancelled", {"requestId": 1}, notification=True)
        assert response.status_code == 202
        assert response.content == b""

    def test_modern_notification_needs_its_headers(self, reader: Any) -> None:
        body, headers = message("notifications/cancelled", {"requestId": 1}, notification=True)
        del headers["Mcp-Method"]
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert _error_code(response) == HEADER_MISMATCH

    def test_modern_unknown_method_is_404(self, reader: Any) -> None:
        response = rpc(reader, "resources/list")
        assert response.status_code == 404
        assert _error_code(response) == METHOD_NOT_FOUND

    def test_modern_legacy_only_method_is_404(self, reader: Any) -> None:
        response = rpc(reader, "ping")
        assert response.status_code == 404
        assert _error_code(response) == METHOD_NOT_FOUND

    def test_legacy_unknown_method_is_200(self, reader: Any) -> None:
        response = rpc(reader, "resources/list", revision=LEGACY)
        assert response.status_code == 200
        assert _error_code(response) == METHOD_NOT_FOUND

    def test_legacy_modern_only_method_is_200(self, reader: Any) -> None:
        response = rpc(reader, "server/discover", revision=LEGACY)
        assert response.status_code == 200
        assert _error_code(response) == METHOD_NOT_FOUND

    @pytest.mark.parametrize("revision", ["2025-06-18", "2099-01-01"])
    def test_meta_outside_the_two_is_unsupported(self, reader: Any, revision: str) -> None:
        body, headers = message("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": revision}})
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        error = payload(response)["error"]
        assert error["code"] == UNSUPPORTED_PROTOCOL_VERSION
        assert error["data"] == {"supported": [LEGACY, MODERN], "requested": revision}

    @pytest.mark.parametrize("header", ["2025-06-18", "2099-01-01"])
    def test_header_outside_the_two_is_unsupported(self, reader: Any, header: str) -> None:
        body, _ = message("tools/list", revision=LEGACY)
        response = call_route(body=body, user=reader, headers={"MCP-Protocol-Version": header})
        assert response.status_code == 400
        error = payload(response)["error"]
        assert error["code"] == UNSUPPORTED_PROTOCOL_VERSION
        assert error["data"]["requested"] == header

    def test_legacy_request_with_no_header_is_unsupported(self, reader: Any) -> None:
        body, _ = message("tools/list", revision=LEGACY)
        response = call_route(body=body, user=reader)
        assert response.status_code == 400
        error = payload(response)["error"]
        assert error["code"] == UNSUPPORTED_PROTOCOL_VERSION
        assert error["data"]["requested"] == "2025-03-26"

    def test_legacy_initialize_with_a_header_is_200(self, reader: Any) -> None:
        body, _ = message(
            "initialize",
            {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
            revision=LEGACY,
        )
        response = call_route(body=body, user=reader, headers={"MCP-Protocol-Version": LEGACY})
        assert response.status_code == 200
        assert payload(response)["result"]["protocolVersion"] == LEGACY

    def test_legacy_unknown_notification_is_202_and_ignored(self, reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("dispatch ran")

        monkeypatch.setattr(protocol, "_dispatch", boom)
        response = rpc(reader, "notifications/cancelled", {"requestId": 1}, revision=LEGACY, notification=True)
        assert response.status_code == 202
        assert response.content == b""

    def test_modern_notification_with_agreeing_headers_is_202_not_404(
        self, reader: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("dispatch ran")

        monkeypatch.setattr(protocol, "_dispatch", boom)
        for method in ("notifications/cancelled", "notifications/initialized", "bogus/notice"):
            response = rpc(reader, method, notification=True)
            assert response.status_code == 202, method
            assert response.content == b""

    def test_legacy_initialized_notification_is_202(self, reader: Any) -> None:
        response = rpc(reader, "notifications/initialized", revision=LEGACY, notification=True)
        assert response.status_code == 202
        assert response.content == b""

    @BOTH
    def test_invalid_params_is_200_invalid_params(self, reader: Any, revision: str) -> None:
        response = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": "not an object"}, revision=revision)
        assert response.status_code == 200
        assert _error_code(response) == INVALID_PARAMS

    @BOTH
    def test_success_is_200_result(self, reader: Any, revision: str) -> None:
        response = rpc(reader, "tools/list", revision=revision)
        assert response.status_code == 200
        assert "tools" in payload(response)["result"]

    @BOTH
    def test_result_failing_its_schema_is_internal_error(
        self, reader: Any, revision: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            protocol.tools, "list_tools", lambda caller, configured: [{"name": 5, "secret-ish": "tool output"}]
        )
        response = rpc(reader, "tools/list", revision=revision)
        assert response.status_code == 200
        body = payload(response)
        assert body["error"]["code"] == INTERNAL_ERROR
        assert "tool output" not in response.content.decode()
        assert "result" not in body


class TestRevisionPrecedence:
    pytestmark = pytest.mark.spec("req-mcp-protocol-7")

    def test_modern_meta_with_legacy_header_is_header_mismatch(self, reader: Any) -> None:
        body, headers = message("tools/list")
        headers["MCP-Protocol-Version"] = LEGACY
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert _error_code(response) == HEADER_MISMATCH

    def test_unknown_meta_with_modern_header_is_unsupported(self, reader: Any) -> None:
        body, headers = message("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": "2099-01-01"}})
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 400
        assert _error_code(response) == UNSUPPORTED_PROTOCOL_VERSION

    def test_no_meta_with_modern_header_is_header_mismatch(self, reader: Any) -> None:
        body, _ = message("tools/list", revision=LEGACY)
        response = call_route(
            body=body, user=reader, headers={"MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/list"}
        )
        assert response.status_code == 400
        assert _error_code(response) == HEADER_MISMATCH

    def test_initialize_with_unserved_meta_is_unsupported(self, reader: Any) -> None:
        body, _ = message(
            "initialize",
            {
                "protocolVersion": LEGACY,
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
                "_meta": {"io.modelcontextprotocol/protocolVersion": "2099-01-01"},
            },
            revision=LEGACY,
        )
        response = call_route(body=body, user=reader)
        assert response.status_code == 400
        assert _error_code(response) == UNSUPPORTED_PROTOCOL_VERSION

    def test_no_meta_with_legacy_header_is_served(self, reader: Any) -> None:
        body, _ = message("tools/list", revision=LEGACY)
        response = call_route(body=body, user=reader, headers={"MCP-Protocol-Version": LEGACY})
        assert response.status_code == 200
        assert "tools" in payload(response)["result"]


@pytest.mark.spec("req-mcp-protocol-6")
class TestOutgoingValidated:
    @BOTH
    @pytest.mark.parametrize(
        ("method", "params"),
        [("tools/list", None), ("tools/call", {"name": DESCRIBE, "arguments": {}})],
    )
    def test_results_validate(self, reader: Any, revision: str, method: str, params: Any) -> None:
        response = rpc(reader, method, params, revision=revision)
        validate_server_result(method, revision, payload(response)["result"])

    def test_handshake_and_discover_validate(self, reader: Any) -> None:
        validate_server_result("server/discover", MODERN, payload(rpc(reader, "server/discover"))["result"])
        init = rpc(
            reader,
            "initialize",
            {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
            revision=LEGACY,
        )
        validate_server_result("initialize", LEGACY, payload(init)["result"])
        validate_server_result("ping", LEGACY, payload(rpc(reader, "ping", revision=LEGACY))["result"])

    def test_forced_invalid_call_result_carries_no_output(self, reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        def broken(*args: Any, **kwargs: Any) -> dict[str, Any]:
            return {"structuredContent": {"leaked": "tool output"}}  # no content: fails both schemas

        monkeypatch.setattr(protocol.tools, "call_tool", broken)
        response = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}})
        assert payload(response)["error"]["code"] == INTERNAL_ERROR
        assert b"tool output" not in response.content


@pytest.mark.spec("req-mcp-protocol-4")
@BOTH
def test_no_stream_no_session(reader: Any, revision: str) -> None:
    for method, params in (
        ("tools/list", None),
        ("tools/call", {"name": DESCRIBE, "arguments": {}}),
        ("bogus/x", None),
    ):
        _assert_no_stream(rpc(reader, method, params, revision=revision))
    _assert_no_stream(call_route(body=b"[]", user=reader))


RAISES = "mcp_test.raises"  # a read tool whose handler raises an untyped exception
_FAULT_TEXT = "handler blew up _LEAK_CANARY"


@pytest.mark.spec("req-mcp-protocol-8")
class TestServerFaultKeepsTheId:
    """A server fault after parsing is answered ``200``/``-32603`` with the request's own id and no detail."""

    @pytest.fixture
    def raising_tool(self, route_config: Any) -> None:
        from django.apps import apps

        from tap_ai import registry
        from tap_ai.registry import Tool, ToolClass, ToolResult

        def boom(inputs: dict[str, Any]) -> ToolResult:
            raise RuntimeError(_FAULT_TEXT)

        registry.register(
            Tool(
                name=RAISES,
                description="A throwaway tool whose handler raises.",
                input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                output_schema={"type": "object", "additionalProperties": False, "properties": {}},
                capability="grid.read",
                tool_class=ToolClass.READ,
                fn=boom,
            ),
            app=apps.get_app_config("tap_ai"),
        )
        route_config.value = {"tools": [RAISES], "allowed_origins": []}

    @BOTH
    @pytest.mark.parametrize("request_id", [7, "call-7"])
    def test_raising_handler_answers_with_the_request_id(
        self, reader: Any, revision: str, request_id: Any, raising_tool: None
    ) -> None:
        body, headers = message(
            "tools/call", {"name": RAISES, "arguments": {}}, revision=revision, request_id=request_id
        )
        response = call_route(body=body, user=reader, headers=headers)
        assert response.status_code == 200
        reply = payload(response)
        assert reply["id"] == request_id
        assert reply["error"] == {"code": INTERNAL_ERROR, "message": "Internal error"}
        assert "result" not in reply
        assert b"_LEAK_CANARY" not in response.content
        assert b"Traceback" not in response.content
        assert b"RuntimeError" not in response.content

    def test_fault_before_the_id_is_known_is_null_id(self, reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        def unparseable(body: bytes) -> Any:
            raise RuntimeError(_FAULT_TEXT)

        monkeypatch.setattr(protocol, "_parse", unparseable)
        response = rpc(reader, "tools/list")
        assert response.status_code == 200
        reply = payload(response)
        assert reply["id"] is None
        assert reply["error"] == {"code": INTERNAL_ERROR, "message": "Internal error"}
        assert b"_LEAK_CANARY" not in response.content

    @BOTH
    def test_faulting_notification_gets_no_answer(
        self, reader: Any, revision: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(request: Any, message: Any) -> Any:
            raise RuntimeError(_FAULT_TEXT)

        monkeypatch.setattr(protocol, "_select_revision", broken)
        response = rpc(reader, "notifications/initialized", revision=revision, notification=True)
        assert response.status_code == 202
        assert response.content == b""
