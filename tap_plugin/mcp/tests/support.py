"""Shared fixtures and helpers for the MCP route's tests (fixtures re-exported by conftest.py).

Everything but the credential is TAP core's real code. The plugin is an installed app (``TAP_PLUGINS`` names
``tap_plugin.mcp.apps.McpConfig``), so ``/api/mcp/`` is mounted by ``tap_api``'s own URLconf and registered with
``tap_auth`` by ``tap_api.api.register_mounts`` with its live ``ApiRoute`` switch (contract #2, M1, M4-M6). The
route's settings are a real ``RunConfiguration`` that CONFIGURES the real ``mcp`` Receiver node, written through
``tap_cares.services.run_configuration`` and read by core's ``route_settings`` (req-tap-api-route-switch-5).

ONE stub remains, the credential: ``request.tap_credential`` (a real ``ResolvedCredential``) and
``request.user`` are set on the request, and the bound ``CallerContext`` carries the token's ``scope_ceiling``,
as ``tap_auth``'s ``CredentialMiddleware`` and ``CallerContextMiddleware`` do for a resolved bearer token
(contract #2, §2-3). A request is dispatched to the resolved view directly, not through the middleware stack,
because minting and resolving a real OAuth token is ``tap_auth``'s to test, not this plugin's.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import resolve
from tap_plugin.mcp import configuration, protocol
from tap_plugin.mcp.settings import API_LABEL

from tap_ai import registry
from tap_ai.registry import Tool, ToolClass, ToolResult
from tap_auth import route_credentials
from tap_auth.route_credentials import ResolvedCredential
from tap_grid.caller_context import CallerContext, get_caller_context, set_caller_context

MOUNT = f"/api/{API_LABEL}/"
DESCRIBE = "grid.schema.describe"
UNLISTED = "mcp_test.unlisted"  # registered, grid.read, never configured
NEEDS_WRITE = "mcp_test.needs_write"  # configured, needs grid.write, which the reader lacks
ECHO = "mcp_test.echo"  # configured, grid.read; returns its input
#: A bearer token value the tests look for everywhere it must not appear (never named *TOKEN/*SECRET).
_LEAK_CANARY = "mcp-leak-canary-7c1e0b5f2d9a4e63"
CLIENT_ID = "claude-code-test-client"
READER_SCOPES = ("grid.read", "grid.discover", "plugins.read")

_OUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean", "description": "Always true."}},
}
_IN = {"type": "object", "additionalProperties": False, "properties": {}}
_ECHO_IN = {
    "type": "object",
    "additionalProperties": False,
    "required": ["word"],
    "properties": {"word": {"type": "string", "maxLength": 8, "description": "A word to echo."}},
}
_ECHO_OUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["word"],
    "properties": {"word": {"type": "string", "description": "The word given."}},
}


@dataclass
class Ran:
    names: list[str] = field(default_factory=list)


@pytest.fixture
def ran() -> Ran:
    return Ran()


@pytest.fixture(autouse=True)
def extra_tools(ran: Ran) -> Iterator[None]:
    """grid.schema.describe stays registered (core's); three throwaway tools are added, then removed."""
    saved = registry._reset_for_tests()
    registry._restore_for_tests(saved)

    def ok(inputs: dict[str, Any], _name: str) -> ToolResult:
        ran.names.append(_name)
        return ToolResult(output={"ok": True})

    def echo(inputs: dict[str, Any]) -> ToolResult:
        ran.names.append(ECHO)
        return ToolResult(output={"word": inputs["word"]})

    app = apps.get_app_config("tap_ai")
    for name, capability in ((UNLISTED, "grid.read"), (NEEDS_WRITE, "grid.write")):
        registry.register(
            Tool(
                name=name,
                description=f"A throwaway tool requiring {capability}.",
                input_schema=_IN,
                output_schema=_OUT,
                capability=capability,
                tool_class=ToolClass.READ,
                fn=lambda inputs, _n=name: ok(inputs, _n),
            ),
            app=app,
        )
    registry.register(
        Tool(
            name=ECHO,
            description="Echo one short word.",
            input_schema=_ECHO_IN,
            output_schema=_ECHO_OUT,
            capability="grid.read",
            tool_class=ToolClass.READ,
            fn=echo,
        ),
        app=app,
    )
    try:
        yield
    finally:
        registry._restore_for_tests(saved)


class Switch:
    """``/api/mcp/``'s route switch, the real ``tap_api`` row (``ApiRoute``), read live by ``tap_api.switch``.

    Switching off goes through ``tap_api.switch.set_serving`` as a ``tap_admin`` operator, as
    ``manage.py api_route off mcp`` does. Switching on writes the row directly, as ``tap_api``'s own tests do:
    ``set_serving`` runs the real preflight first, which refuses while ``TAP_AI_BOUNDS`` is unset (req-mcp-tools-4),
    and this suite leaves the bounds unset so that no test is bounded by accident. The preflight on the real
    ``set_serving`` path is tested in ``test_configuration.py``.
    """

    def __init__(self, operator: Any) -> None:
        self.operator = operator

    @property
    def on(self) -> bool:
        from tap_api.switch import is_serving

        return is_serving(API_LABEL)

    @on.setter
    def on(self, value: bool) -> None:
        from tap_api.models import ApiRoute
        from tap_api.switch import set_serving

        if value:
            ApiRoute.objects.update_or_create(app_label=API_LABEL, defaults={"serving": True})
        else:
            set_serving(API_LABEL, False, user=self.operator)


def operator_user(username: str = "mcp-operator") -> Any:
    """A ``tap_admin`` human: holds ``cares.configure`` and ``cares.activate_receivers`` (configure, then switch)."""
    return _human(username, "tap_admin")


@pytest.fixture(autouse=True)
def switch(db: None, route_config: RouteConfiguration) -> Iterator[Switch]:
    """``/api/mcp/`` registered by core from the installed app, configured, and switched on.

    Core's API is built first (``tap_api.api.build_api``, once per process, as the URLconf does), then
    ``tap_auth``'s mount registry is emptied and refilled by ``tap_api.api.register_mounts`` over
    ``tap_api.mounts.installed_mounts()``, the same call core makes at start-up, and restored afterwards.
    """
    from tap_api.api import build_api, register_mounts
    from tap_api.mounts import installed_mounts

    build_api()
    labels = [m.label for m in installed_mounts()]
    assert API_LABEL in labels, f"tap_plugin.mcp is not an installed app (mounts: {labels}); set TAP_PLUGINS"
    state = Switch(route_config.operator)
    saved = route_credentials._reset_for_tests()
    register_mounts(installed_mounts())
    state.on = True
    try:
        yield state
    finally:
        route_credentials._restore_for_tests(saved)


#: KNOWN CORE DEFECT, strict so it fails the day core is fixed and the mark must come off. Core's
#: ``tap_cares.receivers.nodes.route_settings`` (tap#1807) reads the Receiver node and its configuration under the
#: request's bound ``CallerContext``, so ``tap_grid``'s ORM read backstop holds that read to the BEARER's
#: ``grid.read``. A bearer caller without it (a human with no ``ai.delegate``, or a token whose ceiling leaves
#: ``grid.read`` out) faults the read; ``route_settings`` answers ``None`` and logs an ``unguarded_operation``
#: FLAW, so the route answers ``404``, as if unconfigured, where the spec gives ``capability_denied`` or an empty
#: listing. The route's operator settings are not the caller's read: core is to read them under its own
#: authority. ``unguarded_read()`` and ``acting_as()`` are both off-limits to an API route, so the plugin does
#: not work around it.
SETTINGS_READ_AS_CALLER = pytest.mark.xfail(
    strict=True,
    reason="core route_settings reads the route's configuration as the bearer caller (tap#1807); 404 instead",
)

#: The configuration every test starts with.
DEFAULT_SETTINGS: dict[str, Any] = {"tools": [DESCRIBE, NEEDS_WRITE, ECHO], "allowed_origins": []}


class RouteConfiguration:
    """The ``mcp`` route's RunConfiguration, real: it CONFIGURES the ``mcp`` Receiver node.

    Every write is made as ``operator``, a ``tap_admin`` human, as an operator saving the route's settings would.
    Assigning :attr:`value` writes it:

    - ``None`` deletes the configuration through ``delete_run_configuration`` (a tombstone);
    - settings that pass :data:`~tap_plugin.mcp.configuration.CONFIG_SCHEMA` are created or updated through
      ``create_run_configuration`` / ``update_run_configuration``, which validate them against the declaration;
    - anything else cannot pass that service, so it is written to the stored row directly, "by another path"
      (req-mcp-configuration-4), over a valid configuration created first.
    """

    def __init__(self, operator: Any) -> None:
        self.operator = operator
        self.entity_id: Any = None

    def _as_writer(self) -> Any:
        from tap_auth.actors import acting_as

        return acting_as(self.operator)

    @property
    def value(self) -> dict[str, Any] | None:
        """What core's ``route_settings`` reads for the route right now."""
        from tap_cares.receivers.nodes import route_settings

        return route_settings(API_LABEL)

    @value.setter
    def value(self, settings: Any) -> None:
        if settings is None:
            self.delete()
        elif configuration.schema_errors(settings):
            self.save(DEFAULT_SETTINGS)
            self.write_outside_the_service(settings)
        else:
            self.save(settings)

    def save(self, settings: dict[str, Any]) -> Any:
        """Create the configuration, or replace its settings, through tap_cares' own service."""
        from tap_cares.services.run_configuration import create_run_configuration, update_run_configuration

        with self._as_writer():
            if self.entity_id is None:
                config = create_run_configuration(component=API_LABEL, name="mcp route settings", settings=settings)
                self.entity_id = config.entity_id
            else:
                config = update_run_configuration(self.entity_id, settings=settings)
        return config

    def delete(self) -> None:
        from tap_cares.services.run_configuration import delete_run_configuration

        if self.entity_id is not None:
            with self._as_writer():
                delete_run_configuration(self.entity_id)
            self.entity_id = None

    def write_outside_the_service(self, settings: Any) -> None:
        """Overwrite the stored settings without the service's check, as a row edited by another path would be."""
        from tap_cares.models import RunConfiguration

        RunConfiguration.objects.filter(entity_id=self.entity_id).update(settings=settings)  # type: ignore[misc]  # django-stubs: BaseModel manager


@pytest.fixture
def route_config(db: None) -> RouteConfiguration:
    """The ``mcp`` Receiver node reconciled by core, and one configuration of it saved with DEFAULT_SETTINGS."""
    from tap_auth import sync
    from tap_cares.receivers.nodes import reconcile_receiver_nodes

    sync.sync_auth()
    reconcile_receiver_nodes()
    state = RouteConfiguration(operator_user())
    state.value = DEFAULT_SETTINGS
    return state


def _human(username: str, role: str | None) -> Any:
    user = get_user_model().objects.create_user(username=username, password="x")
    if role is not None:
        user.groups.add(Group.objects.get(name=role))
    return user


@pytest.fixture
def reader(db: None) -> Any:
    """tap_agent_reader: grid.read, grid.discover, plugins.read, ai.delegate."""
    return _human("mcp-reader", "tap_agent_reader")


@pytest.fixture
def viewer(db: None) -> Any:
    """tap_viewer: grid.read and no ai.delegate."""
    return _human("mcp-viewer", "tap_viewer")


_UNSET: Any = object()


def call_route(
    method: str = "POST",
    body: bytes | str = b"",
    *,
    user: Any = None,
    scopes: Any = READER_SCOPES,
    headers: dict[str, str] | None = None,
    bearer: bool = True,
    credential: bool = True,
    content_type: str = "application/json",
    request_hook: Any = None,
) -> HttpResponse:
    """One request through core's URLconf to the mounted router, with the stubbed credential and bound context.

    ``bearer`` sends an ``Authorization`` header; ``credential`` sets ``request.tap_credential`` as the
    middleware would for a resolved token. ``scopes=None`` binds a context with no ceiling (a wiring fault).
    """
    all_headers = dict(headers or {})
    if bearer:
        all_headers["Authorization"] = f"Bearer {_LEAK_CANARY}"
    data = body.encode() if isinstance(body, str) else body
    request = RequestFactory().generic(method, MOUNT, data=data, content_type=content_type, headers=all_headers)
    if user is None:
        from django.contrib.auth.models import AnonymousUser

        request.user = AnonymousUser()
    else:
        request.user = user
    if credential and user is not None:
        request.tap_credential = ResolvedCredential(
            kind="oauth_bearer",
            mount=MOUNT,
            user=user,
            client_id=CLIENT_ID,
            scopes=tuple(scopes or ()),
            credential_handle="token-row-1",
        )
    if request_hook is not None:
        request_hook(request)
    ceiling = None if (scopes is None or not credential) else frozenset(scopes)
    authed = user if (user is not None and user.is_authenticated) else None
    previous = get_caller_context()
    set_caller_context(CallerContext(user=authed, scope_ceiling=ceiling))
    try:
        match = resolve(MOUNT)
        return match.func(request, *match.args, **match.kwargs)
    finally:
        set_caller_context(previous)


def message(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    revision: str = protocol.MODERN,
    request_id: Any = 1,
    notification: bool = False,
) -> tuple[str, dict[str, str]]:
    """A well-formed JSON-RPC body and the headers a conforming client sends with it for ``revision``."""
    params = dict(params or {})
    headers: dict[str, str] = {}
    if revision == protocol.MODERN:
        meta = dict(params.get("_meta") or {})
        meta.setdefault("io.modelcontextprotocol/protocolVersion", protocol.MODERN)
        if not notification:
            meta.setdefault("io.modelcontextprotocol/clientCapabilities", {})
        params["_meta"] = meta
        headers = {"MCP-Protocol-Version": protocol.MODERN, "Mcp-Method": method}
        if method == "tools/call":
            headers["Mcp-Name"] = params.get("name", "")
    elif revision == protocol.LEGACY and method != "initialize":
        headers = {"MCP-Protocol-Version": protocol.LEGACY}
    envelope: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params:
        envelope["params"] = params
    if not notification:
        envelope["id"] = request_id
    return json.dumps(envelope), headers


def rpc(
    user: Any, method: str, params: dict[str, Any] | None = None, *, revision: str = protocol.MODERN, **kw: Any
) -> HttpResponse:
    """Send one conforming message as ``user`` and return the response."""
    notification = kw.pop("notification", False)
    body, headers = message(method, params, revision=revision, notification=notification)
    headers.update(kw.pop("headers", {}) or {})
    return call_route(body=body, user=user, headers=headers, **kw)


def payload(response: HttpResponse) -> dict[str, Any]:
    assert response["Content-Type"] == "application/json"
    return json.loads(response.content)
