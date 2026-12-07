"""Shared fixtures and helpers for the MCP route's tests (fixtures re-exported by conftest.py).

The mount and switch are ``tap_api``'s real code: ``tests/urls.py`` mounts the router with ``tap_api``'s
pipeline, and ``/api/mcp/`` is registered by ``tap_api.api.register_mounts`` with its live ``ApiRoute`` switch
(contract #2, M1, M4-M6). Two stubs stand in for unmerged core work, each named where it is made:

- the credential: ``request.tap_credential`` (a real ``ResolvedCredential``) and ``request.user`` are set on the
  request, and the bound ``CallerContext`` carries the token's ``scope_ceiling``, as ``tap_auth``'s
  ``CredentialMiddleware`` and ``CallerContextMiddleware`` do for a resolved bearer token (contract #2, §2-3);
- the settings: ``tap_plugin.mcp.settings.stored_configuration`` returns what the test saves, standing in for
  the ``mcp`` RunConfiguration (tap-api Q7).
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
from tap_plugin.mcp import protocol, settings

from tap_ai import registry
from tap_ai.registry import Tool, ToolClass, ToolResult
from tap_auth import route_credentials
from tap_auth.route_credentials import ResolvedCredential
from tap_grid.caller_context import CallerContext, get_caller_context, set_caller_context

MOUNT = "/api/mcp/"
URLCONF = "tap_plugin.mcp.tests.urls"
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
    """``/api/mcp/``'s route switch, the real ``tap_api`` row (``ApiRoute``), read live by ``tap_api.switch``."""

    @property
    def on(self) -> bool:
        from tap_api.switch import is_serving

        return is_serving("mcp")

    @on.setter
    def on(self, value: bool) -> None:
        from tap_api.models import ApiRoute

        ApiRoute.objects.update_or_create(app_label="mcp", defaults={"serving": value})


@pytest.fixture(autouse=True)
def switch(db: None) -> Iterator[Switch]:
    """``/api/mcp/`` registered by ``tap_api.api.register_mounts`` with its live switch reader, switched on.

    The row is written directly rather than through ``tap_api.switch.set_serving``, whose preflight reads a
    configuration the plugin cannot store yet (tap-api Q7); ``req-mcp-configuration-1`` tests the preflight.
    """
    from tap_plugin.mcp.tests import urls

    state = Switch()
    saved = route_credentials._reset_for_tests()
    urls.register()
    state.on = True
    try:
        yield state
    finally:
        route_credentials._restore_for_tests(saved)


@dataclass
class Saved:
    """STUB (tap-api Q7): the stored configuration; ``None`` is no configuration saved."""

    value: Any = field(default_factory=lambda: {"tools": [DESCRIBE, NEEDS_WRITE, ECHO], "allowed_origins": []})


@pytest.fixture(autouse=True)
def saved(monkeypatch: pytest.MonkeyPatch) -> Saved:
    state = Saved()
    monkeypatch.setattr(settings, "stored_configuration", lambda: state.value)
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
    """One request through the mounted router, with the stubbed credential and bound context.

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
        match = resolve(MOUNT, urlconf=URLCONF)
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
