"""Operator settings: required, read live, failing closed, read-only per request (req-mcp-configuration).

Every configuration here is a real ``RunConfiguration`` of the ``mcp`` Receiver node (``support.RouteConfiguration``),
read by core's ``route_settings``; ``api_route on`` is ``tap_api.switch.set_serving``, which runs the installed
app's real preflight. Refusing an unknown or non-``read`` tool when the configuration is WRITTEN
(req-mcp-configuration-2, -5) is deferred by owner ruling Q-V: the tests tagged with those ACIDs check
:func:`~tap_plugin.mcp.configuration.validate_configuration`, which the preflight applies, not a write-time refusal.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.apps import apps
from django.test import override_settings
from tap_plugin.mcp import configuration
from tap_plugin.mcp.apps import McpConfig
from tap_plugin.mcp.settings import API_LABEL
from tap_plugin.mcp.tests.support import DESCRIBE, ECHO, UNLISTED, Ran, RouteConfiguration, Switch, payload, rpc

from tap_ai import registry
from tap_ai.bounds import BOUND_NAMES
from tap_ai.registry import ToolClass

ALL_BOUNDS = dict.fromkeys(BOUND_NAMES, 1000)


@pytest.fixture
def app_config() -> McpConfig:
    """The installed app, as core's mount and switch see it."""
    config = apps.get_app_config(API_LABEL)
    assert isinstance(config, McpConfig)
    return config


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
    def test_no_configuration_refuses(self, app_config: McpConfig, route_config: RouteConfiguration) -> None:
        route_config.value = None
        problems = app_config.api_route_preflight()
        assert len(problems) == 1
        assert "no valid run configuration" in problems[0]
        assert "'tools'" in problems[0] and "'allowed_origins'" in problems[0]

    @override_settings(TAP_AI_BOUNDS=ALL_BOUNDS)
    @pytest.mark.parametrize("missing", [["tools"], ["allowed_origins"], ["tools", "allowed_origins"]])
    def test_each_missing_field_is_named(
        self, app_config: McpConfig, route_config: RouteConfiguration, missing: list[str]
    ) -> None:
        """Core's write path refuses a configuration missing a field, naming it; one edited by another path to
        lack it reads as no configuration, and the preflight names every required field."""
        from tap_cares.services.run_configuration import RunConfigurationRefused

        value = {"tools": [DESCRIBE], "allowed_origins": []}
        for name in missing:
            del value[name]
        with pytest.raises(RunConfigurationRefused) as refused:
            route_config.save(value)
        refusal = " ".join(f"{where} {why}" for where, why in refused.value.errors)
        for name in missing:
            assert repr(name) in refusal
        route_config.value = value  # by another path
        assert route_config.value is None
        (problem,) = app_config.api_route_preflight()
        assert "no valid run configuration" in problem
        for name in configuration.REQUIRED_FIELDS:
            assert repr(name) in problem

    @override_settings(TAP_AI_BOUNDS=ALL_BOUNDS)
    def test_complete_configuration_passes(self, app_config: McpConfig) -> None:
        assert app_config.api_route_preflight() == []

    def test_api_route_on_runs_the_real_preflight(self, switch: Switch, route_config: RouteConfiguration) -> None:
        """``api_route on mcp`` (``tap_api.switch.set_serving``) refuses while unconfigured and serves once saved."""
        from tap_api.switch import SwitchRefused, set_serving

        switch.on = False
        route_config.value = None
        with override_settings(TAP_AI_BOUNDS=ALL_BOUNDS), pytest.raises(SwitchRefused) as refused:
            set_serving(API_LABEL, True, user=switch.operator)
        assert len(refused.value.problems) == 1
        assert "no valid run configuration" in refused.value.problems[0]
        assert switch.on is False
        route_config.value = {"tools": [DESCRIBE], "allowed_origins": []}
        with override_settings(TAP_AI_BOUNDS=ALL_BOUNDS):
            assert set_serving(API_LABEL, True, user=switch.operator).serving is True
        assert switch.on is True


@pytest.mark.spec("req-mcp-configuration-1")
def test_the_route_declares_its_settings_to_core(app_config: McpConfig) -> None:
    """The installed app's ``api_route_settings()`` passes core's ``check_declaration``, as boot requires."""
    from tap_cares.receivers.nodes import declaration_of, route_declaration

    declaration = declaration_of(app_config)
    assert declaration.configurable
    assert declaration.schema_version == 1
    assert declaration.schema == configuration.CONFIG_SCHEMA
    assert not declaration.migrations
    assert route_declaration(API_LABEL) == declaration


@pytest.mark.spec("req-mcp-tools-4")
class TestBoundsRequired:
    @override_settings(TAP_AI_BOUNDS=None)
    def test_unset_bounds_refuse_naming_them(self, app_config: McpConfig) -> None:
        problems = app_config.api_route_preflight()
        assert len(problems) == 1
        assert "TAP_AI_BOUNDS" in problems[0]

    @override_settings(TAP_AI_BOUNDS={"requests_per_window": 10})
    def test_partial_bounds_refuse_naming_the_rest(self, app_config: McpConfig) -> None:
        (problem,) = app_config.api_route_preflight()
        assert "TAP_AI_BOUNDS" in problem
        assert "window_seconds" in problem
        assert "requests_per_window" not in problem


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
def test_missing_or_invalid_configuration_fails_closed(
    reader: Any, route_config: RouteConfiguration, ran: Ran, stored: Any
) -> None:
    route_config.value = {"tools": [ECHO], "allowed_origins": []}
    assert rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}}).status_code == 200
    assert ran.names == [ECHO]
    route_config.value = stored
    response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    assert response.status_code == 404
    assert ran.names == [ECHO]


@pytest.mark.django_db
@pytest.mark.spec("req-mcp-configuration-3")
def test_live_edits_take_effect_on_the_next_request(reader: Any, route_config: Any, ran: Ran) -> None:
    route_config.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
    names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
    assert ECHO in names
    route_config.value = {"tools": [DESCRIBE], "allowed_origins": []}
    names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
    assert names == [DESCRIBE]
    response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    error = payload(response)["error"]
    assert error["data"]["code"] == "unknown_tool"
    assert ran.names == []


@pytest.mark.django_db
@pytest.mark.spec("req-mcp-configuration-6")
class TestReadOnlyPerRequest:
    def test_reclassified_tool_is_dropped(
        self, reader: Any, route_config: Any, ran: Ran, write_class_echo: None
    ) -> None:
        route_config.value = {"tools": [DESCRIBE, ECHO], "allowed_origins": []}
        names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
        assert names == [DESCRIBE]
        response = rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
        assert payload(response)["error"]["data"]["code"] == "unknown_tool"
        assert ran.names == []

    def test_unregistered_tool_is_dropped(self, reader: Any, route_config: Any) -> None:
        route_config.value = {"tools": [DESCRIBE, UNLISTED], "allowed_origins": []}
        saved_registry = registry._reset_for_tests()
        registry._restore_for_tests({k: v for k, v in saved_registry.items() if k != UNLISTED})
        try:
            names = [t["name"] for t in payload(rpc(reader, "tools/list"))["result"]["tools"]]
            assert names == [DESCRIBE]
        finally:
            registry._restore_for_tests(saved_registry)
