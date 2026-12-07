"""Operator settings: required, checked on write, read live, read-only per request (req-mcp-configuration).

The write path (tap_api's RunConfiguration, tap-api Q7) and ``manage.py api_route on`` are not merged. The
write-time check is :func:`tap_plugin.mcp.configuration.validate_configuration`, which that write path is to
call, and ``api_route on`` calls :meth:`McpConfig.api_route_preflight`; both are tested directly here.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
import tap_plugin.mcp
from django.test import override_settings
from tap_plugin.mcp import configuration
from tap_plugin.mcp.apps import McpConfig
from tap_plugin.mcp.tests.support import DESCRIBE, ECHO, UNLISTED, Ran, payload, rpc

from tap_ai import registry
from tap_ai.bounds import BOUND_NAMES
from tap_ai.registry import ToolClass

ALL_BOUNDS = dict.fromkeys(BOUND_NAMES, 1000)


@pytest.fixture
def app_config() -> McpConfig:
    return McpConfig("tap_plugin.mcp", tap_plugin.mcp)


@pytest.fixture
def write_class_echo() -> Iterator[None]:
    """Reclassify the echo tool as write in place, as a later release might; the registry refuses to register one."""
    saved = registry._reset_for_tests()
    registry._restore_for_tests(saved)
    registry._REGISTRY[ECHO] = replace(registry._REGISTRY[ECHO], tool_class=ToolClass.WRITE)
    try:
        yield
    finally:
        registry._REGISTRY[ECHO] = replace(registry._REGISTRY[ECHO], tool_class=ToolClass.READ)


@pytest.mark.spec("req-mcp-configuration-1")
class TestNothingServesUnconfigured:
    @override_settings(TAP_AI_BOUNDS=ALL_BOUNDS)
    def test_no_configuration_refuses(self, app_config: McpConfig, saved: Any) -> None:
        saved.value = None
        problems = app_config.api_route_preflight()
        assert len(problems) == 1
        assert "no run configuration" in problems[0]

    @override_settings(TAP_AI_BOUNDS=ALL_BOUNDS)
    @pytest.mark.parametrize("missing", [["tools"], ["allowed_origins"], ["tools", "allowed_origins"]])
    def test_each_missing_field_is_named(self, app_config: McpConfig, saved: Any, missing: list[str]) -> None:
        value = {"tools": [DESCRIBE], "allowed_origins": []}
        for name in missing:
            del value[name]
        saved.value = value
        problems = app_config.api_route_preflight()
        assert len(problems) == len(missing)
        for name in missing:
            assert any(repr(name) in p for p in problems)

    @override_settings(TAP_AI_BOUNDS=ALL_BOUNDS)
    def test_complete_configuration_passes(self, app_config: McpConfig) -> None:
        assert app_config.api_route_preflight() == []


@pytest.mark.spec("req-mcp-tools-4")
class TestBoundsRequired:
    @override_settings(TAP_AI_BOUNDS=None)
    def test_unset_bounds_refuse_naming_them(self, app_config: McpConfig) -> None:
        problems = app_config.api_route_preflight()
        assert len(problems) == 1
        assert "TAP_AI_BOUNDS" in problems[0]

    @override_settings(TAP_AI_BOUNDS={"rows_per_result": 10})
    def test_partial_bounds_refuse_naming_the_rest(self, app_config: McpConfig) -> None:
        (problem,) = app_config.api_route_preflight()
        assert "TAP_AI_BOUNDS" in problem
        assert "bytes_per_response" in problem
        assert "rows_per_result" not in problem


@pytest.mark.spec("req-mcp-configuration-2")
def test_unknown_tool_refused_by_name() -> None:
    problems = configuration.validate_configuration({"tools": [DESCRIBE, "no.such.tool"], "allowed_origins": []})
    assert len(problems) == 1
    assert "'no.such.tool'" in problems[0]
    assert configuration.validate_configuration({"tools": [DESCRIBE], "allowed_origins": []}) == []


@pytest.mark.spec("req-mcp-configuration-5")
def test_non_read_tool_refused_by_name(write_class_echo: None) -> None:
    problems = configuration.validate_configuration({"tools": [DESCRIBE, ECHO], "allowed_origins": []})
    assert len(problems) == 1
    assert repr(ECHO) in problems[0]
    assert "write" in problems[0]


def test_schema_refuses_bad_shapes() -> None:
    for bad in (
        [],
        {"tools": "grid.schema.describe", "allowed_origins": []},
        {"tools": [], "allowed_origins": ["https://app.example/path"]},
        {"tools": [], "allowed_origins": ["app.example"]},
        {"tools": [], "allowed_origins": [], "extra": 1},
    ):
        assert configuration.schema_errors(bad), bad
    assert configuration.schema_errors({"tools": [], "allowed_origins": ["http://localhost:3000"]}) == []


@pytest.mark.django_db
@pytest.mark.spec("req-mcp-configuration-4")
@pytest.mark.parametrize(
    "stored",
    [None, {"tools": [ECHO]}, {"allowed_origins": []}, {"tools": ECHO, "allowed_origins": []}, ["not", "a", "map"]],
)
def test_missing_or_invalid_configuration_fails_closed(reader: Any, saved: Any, ran: Ran, stored: Any) -> None:
    saved.value = {"tools": [ECHO], "allowed_origins": []}
    assert rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}}).status_code == 200
    assert ran.names == [ECHO]
    saved.value = stored
    response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    assert response.status_code == 404
    assert ran.names == [ECHO]


@pytest.mark.django_db
@pytest.mark.spec("req-mcp-configuration-3")
def test_live_edits_take_effect_on_the_next_request(reader: Any, saved: Any, ran: Ran) -> None:
    saved.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
    names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
    assert ECHO in names
    saved.value = {"tools": [DESCRIBE], "allowed_origins": []}
    names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
    assert names == [DESCRIBE]
    response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    error = payload(response)["error"]
    assert error["data"]["code"] == "unknown_tool"
    assert ran.names == []


@pytest.mark.django_db
@pytest.mark.spec("req-mcp-configuration-6")
class TestReadOnlyPerRequest:
    def test_reclassified_tool_is_dropped(self, reader: Any, saved: Any, ran: Ran, write_class_echo: None) -> None:
        saved.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
        names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
        assert names == [DESCRIBE]
        response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        assert payload(response)["error"]["data"]["code"] == "unknown_tool"
        assert ran.names == []

    def test_unregistered_tool_is_dropped(self, reader: Any, saved: Any) -> None:
        saved.value = {"tools": [DESCRIBE, UNLISTED], "allowed_origins": []}
        saved_registry = registry._reset_for_tests()
        registry._restore_for_tests({k: v for k, v in saved_registry.items() if k != UNLISTED})
        try:
            names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
            assert names == [DESCRIBE]
        finally:
            registry._restore_for_tests(saved_registry)
