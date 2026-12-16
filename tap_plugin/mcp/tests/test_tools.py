"""Tools from the registry: one disclosure set, the delegate gate, the step-up, MCP results (req-mcp-tools)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from django.test import override_settings
from mcp_types.jsonrpc import INVALID_PARAMS
from mcp_types.methods import validate_server_result
from tap_plugin.mcp.protocol import LEGACY, MODERN
from tap_plugin.mcp.tests.support import (
    DESCRIBE,
    ECHO,
    NEEDS_WRITE,
    READER_SCOPES,
    UNLISTED,
    Ran,
    payload,
    rpc,
)

from tap_ai import audit, registry
from tap_ai.registry import Tool, ToolClass, ToolResult

pytestmark = pytest.mark.django_db

BOTH = pytest.mark.parametrize("revision", [MODERN, LEGACY])
EXAMPLES = Path(__file__).resolve().parent / "examples"
NESTED = "mcp_test.nested"  # declares grid.read; its body asks for grid.discover


def _listed(response: Any) -> list[str]:
    return [t["name"] for t in payload(response)["result"]["tools"]]


def _records(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [r.message_data for r in caplog.records if getattr(r, "message_code", None) == audit.MESSAGE_CODE]  # type: ignore[attr-defined]


@pytest.mark.spec("req-mcp-tools-1")
class TestListingIsTheIntersection:
    @BOTH
    def test_configured_held_and_covered(self, reader: Any, revision: str) -> None:
        # Configured: DESCRIBE, NEEDS_WRITE, ECHO. The human lacks grid.write; UNLISTED is not configured.
        assert _listed(rpc(reader, "tools/list", revision=revision)) == [DESCRIBE, ECHO]

    def test_token_scopes_narrow_the_listing(self, reader: Any) -> None:
        assert _listed(rpc(reader, "tools/list", scopes=("grid.read",))) == [ECHO]

    def test_an_idp_jwt_issuers_scopes_narrow_the_listing_the_same_way(self, reader: Any) -> None:
        # An idp_jwt request's ceiling is its issuer's fixed scopes (core, req-tap-auth-idp-jwt-5).
        assert _listed(rpc(reader, "tools/list", kind="idp_jwt", scopes=("grid.read",))) == [ECHO]
        assert _listed(rpc(reader, "tools/list", kind="idp_jwt")) == [DESCRIBE, ECHO]

    def test_delegate_holder_with_covering_token_lists_and_calls(self, reader: Any, ran: Ran) -> None:
        # ai.delegate is held by the human and is never a token scope: READER_SCOPES leaves it out.
        assert "ai.delegate" not in READER_SCOPES
        assert ECHO in _listed(rpc(reader, "tools/list"))
        response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        assert payload(response)["result"]["structuredContent"] == {"word": "hi"}
        assert ran.names == [ECHO]

    @BOTH
    def test_nothing_without_delegate(self, viewer: Any, revision: str) -> None:
        response = rpc(viewer, "tools/list", revision=revision)
        assert response.status_code == 200
        assert _listed(response) == []


@pytest.mark.spec("req-mcp-tools-2")
@BOTH
def test_step_up_is_named(reader: Any, revision: str, caplog: pytest.LogCaptureFixture) -> None:
    # The human holds ai.delegate and grid.discover; the token's scopes leave grid.discover out.
    caplog.set_level(logging.INFO, logger=audit.__name__)
    response = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}}, revision=revision, scopes=("grid.read",))
    assert response.status_code == 403
    assert response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="grid.discover"'
    error = payload(response)["error"]
    assert error["data"]["code"] == "insufficient_scope"
    assert error["data"]["scopes"] == ["grid.discover"]
    (record,) = _records(caplog)
    assert record["outcome"] == "error"
    assert record["error_code"] == "insufficient_scope"
    assert record["rows"] is None and record["output_bytes"] is None  # it did not run


@pytest.mark.spec("req-mcp-tools-5")
@BOTH
def test_delegate_gate_before_any_name(viewer: Any, revision: str, ran: Ran, route_config: Any) -> None:
    route_config.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
    answers = []
    for name in (ECHO, DESCRIBE, UNLISTED, "no.such.tool"):
        response = rpc(viewer, "tools/call", {"name": name, "arguments": {}}, revision=revision)
        assert response.status_code == 200
        assert not response.has_header("WWW-Authenticate")
        error = payload(response)["error"]
        assert error["data"]["code"] == "capability_denied"
        assert error["data"]["capability"] == "ai.delegate"
        assert "known" not in error["data"]
        answers.append(error)
    assert all(answer == answers[0] for answer in answers)
    assert ran.names == []
    assert _listed(rpc(viewer, "tools/list", revision=revision)) == []


@pytest.mark.spec("req-mcp-tools-3")
@BOTH
def test_unknown_is_unknown(reader: Any, revision: str, ran: Ran) -> None:
    errors = []
    for name in (UNLISTED, NEEDS_WRITE, "no.such.tool"):
        response = rpc(reader, "tools/call", {"name": name, "arguments": {}}, revision=revision)
        assert response.status_code == 200
        error = payload(response)["error"]
        assert error["code"] == INVALID_PARAMS
        assert error["data"]["code"] == "unknown_tool"
        errors.append(error["data"]["known"])
    assert errors == [[DESCRIBE, ECHO]] * 3
    assert errors[0] == _listed(rpc(reader, "tools/list", revision=revision))
    assert ran.names == []


@pytest.mark.spec("req-mcp-tools-7")
class TestCeilingRequired:
    def test_no_ceiling_is_500_and_nothing_runs(self, reader: Any, ran: Ran, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=audit.__name__)
        response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}}, scopes=None)
        assert response.status_code == 500
        assert response.content == b""
        assert ran.names == []
        assert _records(caplog) == []

    def test_empty_ceiling_lists_nothing(self, reader: Any) -> None:
        assert _listed(rpc(reader, "tools/list", scopes=())) == []


@pytest.mark.spec("req-mcp-tools-6")
class TestResultsAreMcpResults:
    @BOTH
    def test_listing_carries_the_registry_schemas(self, reader: Any, revision: str) -> None:
        tool = next(
            t for t in payload(rpc(reader, "tools/list", revision=revision))["result"]["tools"] if t["name"] == DESCRIBE
        )
        declared = next(t for t in registry.all_tools() if t.name == DESCRIBE)
        assert tool["description"] == declared.description
        assert tool["inputSchema"] == declared.input_schema
        assert tool["outputSchema"] == declared.output_schema

    @BOTH
    def test_success_is_structured_content_plus_text(self, reader: Any, revision: str) -> None:
        result = payload(rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}}, revision=revision))["result"]
        (block,) = result["content"]
        assert block["type"] == "text"
        assert json.loads(block["text"]) == result["structuredContent"]
        assert "isError" not in result or result["isError"] is False
        if revision == MODERN:
            assert result["resultType"] == "complete"
        else:
            assert "resultType" not in result

    @BOTH
    def test_rejected_input_is_is_error(self, reader: Any, revision: str) -> None:
        response = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {"bogus": 1}}, revision=revision)
        assert response.status_code == 200
        result = payload(response)["result"]
        assert result["isError"] is True
        (block,) = result["content"]
        assert json.loads(block["text"])["error"]["code"] == "invalid_input"
        assert "structuredContent" not in result

    def test_bound_exceeded_is_is_error(self, reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        """The registry's fixed byte backstop (16 MiB, tap Q21c), shrunk here so a small output crosses it."""
        from tap_ai import bounds

        monkeypatch.setattr(bounds, "BYTES_PER_RESPONSE_BACKSTOP", 1)
        result = payload(rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}}))["result"]
        assert result["isError"] is True
        assert json.loads(result["content"][0]["text"])["error"]["code"] == "result_too_large"

    @BOTH
    def test_undeclared_nested_capability_is_is_error_not_step_up(
        self, reader: Any, revision: str, route_config: Any, ran: Ran
    ) -> None:
        """tap#1816: a ScopeDenied inside a tool is ``execution_failed`` (a declaration defect), never a step-up.

        The tool declares ``grid.read``; its body asks for ``grid.discover``, which the human holds and the token's
        ceiling leaves out. The registry answers ``execution_failed`` naming the undeclared capability, and the
        route carries it as an ``isError: true`` result, not a JSON-RPC error and not a ``403`` challenge.
        """
        from django.apps import apps

        from tap_auth.enforcement import authorized
        from tap_grid.caller_context import get_caller_context

        def nested(inputs: dict[str, Any]) -> ToolResult:
            ran.names.append(NESTED)
            with authorized(get_caller_context(), "grid.discover", operation="mcp_test.nested"):
                return ToolResult(output={"ok": True})

        registry.register(
            Tool(
                name=NESTED,
                description="A throwaway tool whose body needs a capability it does not declare.",
                input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                output_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["ok"],
                    "properties": {"ok": {"type": "boolean", "description": "Always true."}},
                },
                capability="grid.read",
                tool_class=ToolClass.READ,
                fn=nested,
            ),
            app=apps.get_app_config("tap_ai"),
        )
        route_config.value = {"tools": [NESTED], "allowed_origins": []}
        response = rpc(
            reader, "tools/call", {"name": NESTED, "arguments": {}}, revision=revision, scopes=("grid.read",)
        )
        assert response.status_code == 200
        assert not response.has_header("WWW-Authenticate")
        body = payload(response)
        assert "error" not in body
        result = body["result"]
        assert result["isError"] is True
        assert "structuredContent" not in result
        (block,) = result["content"]
        error = json.loads(block["text"])["error"]
        assert error["code"] == "execution_failed"
        assert error["undeclared_capability"] == "grid.discover"
        assert ran.names == [NESTED]
        validate_server_result("tools/call", revision, result)

    @pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.json")), ids=lambda p: p.name)
    def test_examples_are_valid_results(self, path: Path) -> None:
        example = json.loads(path.read_text())
        validate_server_result(example["method"], example["revision"], example["response"]["result"])

    def test_one_example_of_each(self) -> None:
        names = {p.name for p in EXAMPLES.glob("*.json")}
        for revision in (MODERN, LEGACY):
            for kind in ("tools-list", "tools-call-success", "tools-call-is-error"):
                assert f"{revision}.{kind}.json" in names
