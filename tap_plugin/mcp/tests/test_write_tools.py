"""Write tools over the route: listed by the install, hinted, and stepped up per scope (req-mcp-write-tools).

The tool here is a throwaway ``write``-class registry tool shaped like core's GRIFT submission: it is admitted by
``grid.import_grift``, also requires ``grid.read`` and ``grid.write``, and declares ``grid.delete`` as a capability
only some inputs need (``may_require``). It lands nothing; what is under test is what this route does with a write
tool, which is to add nothing of its own to the registry's answer.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from django.apps import apps
from tap_ai import registry
from tap_ai.registry import Tool, ToolClass, ToolResult
from tap_auth.policy import authorize
from tap_grid.caller_context import get_caller_context

from tap_plugin.mcp import configuration
from tap_plugin.mcp.protocol import LEGACY, MODERN
from tap_plugin.mcp.tests.support import (
    DESCRIBE,
    ECHO,
    Ran,
    operator_user,
    payload,
    rpc,
)

pytestmark = pytest.mark.django_db

BOTH = pytest.mark.parametrize("revision", [MODERN, LEGACY])
WRITES = "mcp_test.writes"
REQUIRED = ("grid.import_grift", "grid.read", "grid.write")
SETTINGS: dict[str, Any] = {"tools": [DESCRIBE, WRITES], "allowed_origins": []}

_IN = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"removes": {"type": "boolean", "description": "Whether this input removes something."}},
}
_OUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean", "description": "Always true."}},
}


@pytest.fixture
def write_tool(ran: Ran) -> Iterator[None]:
    """Register the throwaway write tool beside the fixtures' read tools; ``extra_tools`` restores the registry."""

    def writes(inputs: dict[str, Any]) -> ToolResult:
        if inputs.get("removes"):
            authorize(get_caller_context(), "grid.delete", operation=WRITES)
        ran.names.append(WRITES)
        return ToolResult(output={"ok": True})

    registry.register(
        Tool(
            name=WRITES,
            description="A throwaway write tool; an input that removes something needs grid.delete.",
            input_schema=_IN,
            output_schema=_OUT,
            capability="grid.import_grift",
            also_requires=("grid.read", "grid.write"),
            may_require=("grid.delete",),
            tool_class=ToolClass.WRITE,
            fn=writes,
        ),
        app=apps.get_app_config("tap_ai"),
    )
    yield


@pytest.fixture
def writer(db: None) -> Any:
    """A person who holds every capability, ``ai.delegate`` and ``grid.delete`` among them (``tap_admin``)."""
    return operator_user("mcp-writer")


def _entries(response: Any) -> dict[str, dict[str, Any]]:
    return {t["name"]: t for t in payload(response)["result"]["tools"]}


@pytest.mark.spec("req-mcp-write-tools-1")
class TestAListedWriteToolIsServed:
    @BOTH
    def test_it_is_listed_and_runs(
        self, writer: Any, route_config: Any, write_tool: None, ran: Ran, revision: str
    ) -> None:
        route_config.value = SETTINGS
        assert WRITES in _entries(rpc(writer, "tools/list", revision=revision, scopes=REQUIRED))
        response = rpc(writer, "tools/call", {"name": WRITES, "arguments": {}}, revision=revision, scopes=REQUIRED)
        assert response.status_code == 200
        assert payload(response)["result"]["structuredContent"] == {"ok": True}
        assert ran.names == [WRITES]

    def test_the_configuration_naming_it_is_valid(self, write_tool: None) -> None:
        assert configuration.validate_configuration(SETTINGS) == []

    def test_a_person_without_the_capability_sees_no_such_tool(
        self, reader: Any, route_config: Any, write_tool: None, ran: Ran
    ) -> None:
        # tap_agent_reader holds no grid.write: the registry hides the tool and answers as for an unknown one.
        route_config.value = SETTINGS
        assert WRITES not in _entries(rpc(reader, "tools/list"))
        response = rpc(reader, "tools/call", {"name": WRITES, "arguments": {}})
        assert payload(response)["error"]["data"]["code"] == "unknown_tool"
        assert ran.names == []


@pytest.mark.spec("req-mcp-write-tools-2")
def test_an_unlisted_write_tool_is_not_served(writer: Any, route_config: Any, write_tool: None, ran: Ran) -> None:
    """The install's ``tools`` list is the switch: registered and held is not enough."""
    route_config.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
    scopes = (*REQUIRED, "grid.delete", "grid.discover")
    assert WRITES not in _entries(rpc(writer, "tools/list", scopes=scopes))
    response = rpc(writer, "tools/call", {"name": WRITES, "arguments": {}}, scopes=scopes)
    assert response.status_code == 200
    assert payload(response)["error"]["data"]["code"] == "unknown_tool"
    assert ran.names == []


@pytest.mark.spec("req-mcp-write-tools-3")
@BOTH
def test_each_entry_carries_its_class_as_hints(writer: Any, route_config: Any, write_tool: None, revision: str) -> None:
    route_config.value = SETTINGS
    entries = _entries(rpc(writer, "tools/list", revision=revision, scopes=(*REQUIRED, "grid.discover")))
    assert entries[DESCRIBE]["annotations"] == {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
    }
    assert entries[WRITES]["annotations"] == {
        "readOnlyHint": False,
        "destructiveHint": True,
        "openWorldHint": False,
    }


@pytest.mark.spec("req-mcp-write-tools-4")
@BOTH
def test_a_missing_required_scope_is_a_named_step_up(
    writer: Any, route_config: Any, write_tool: None, ran: Ran, revision: str
) -> None:
    """The person holds grid.write and the token's scopes omit it (core's req-tap-auth-oauth-scopes-2)."""
    route_config.value = SETTINGS
    response = rpc(
        writer,
        "tools/call",
        {"name": WRITES, "arguments": {}},
        revision=revision,
        scopes=("grid.import_grift", "grid.read"),
    )
    assert response.status_code == 403
    assert response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="grid.write"'
    data = payload(response)["error"]["data"]
    assert data["code"] == "insufficient_scope"
    assert data["scopes"] == ["grid.write"]
    assert ran.names == []


@pytest.mark.spec("req-mcp-write-tools-5")
class TestAnInputDependentScopeIsAStepUp:
    """``grid.delete`` is asked for only by an input that removes something (core's req-tap-ai-tool-may-require-3,
    req-tap-auth-oauth-scopes-5)."""

    @BOTH
    def test_an_input_that_needs_it_is_refused_naming_it(
        self, writer: Any, route_config: Any, write_tool: None, ran: Ran, revision: str
    ) -> None:
        route_config.value = SETTINGS
        response = rpc(
            writer,
            "tools/call",
            {"name": WRITES, "arguments": {"removes": True}},
            revision=revision,
            scopes=REQUIRED,
        )
        assert response.status_code == 403
        assert response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="grid.delete"'
        data = payload(response)["error"]["data"]
        assert data["code"] == "insufficient_scope"
        assert data["scopes"] == ["grid.delete"]
        assert ran.names == []

    def test_an_input_that_does_not_need_it_runs_on_the_same_token(
        self, writer: Any, route_config: Any, write_tool: None, ran: Ran
    ) -> None:
        route_config.value = SETTINGS
        # Listed without grid.delete in the token: a capability only some inputs need hides nothing.
        assert WRITES in _entries(rpc(writer, "tools/list", scopes=REQUIRED))
        response = rpc(writer, "tools/call", {"name": WRITES, "arguments": {"removes": False}}, scopes=REQUIRED)
        assert response.status_code == 200
        assert payload(response)["result"]["structuredContent"] == {"ok": True}
        assert ran.names == [WRITES]

    def test_with_the_scope_the_same_input_runs(
        self, writer: Any, route_config: Any, write_tool: None, ran: Ran
    ) -> None:
        route_config.value = SETTINGS
        response = rpc(
            writer, "tools/call", {"name": WRITES, "arguments": {"removes": True}}, scopes=(*REQUIRED, "grid.delete")
        )
        assert response.status_code == 200
        assert ran.names == [WRITES]
