"""The route: bearer only, POST only, off means not found, and the stated check order (req-mcp-route)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from django.test import override_settings
from tap_plugin.mcp import protocol, settings
from tap_plugin.mcp.tests.support import MOUNT, Switch, call_route, message, rpc

pytestmark = pytest.mark.django_db

#: Turns the agent authorization server on for the challenge builder (tap_auth.agent_tokens.server_enabled).
OAUTH_ON = override_settings(TAP_AGENT_OAUTH={"enabled": True})


def _forbid_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("handler code ran")

    monkeypatch.setattr(settings, "current_settings", boom)
    monkeypatch.setattr(protocol, "handle", boom)


@pytest.mark.spec("req-mcp-route-1")
@OAUTH_ON
def test_session_cookie_alone_is_401_with_discovery(reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _forbid_handler(monkeypatch)
    body, headers = message("tools/list")
    response = call_route(body=body, user=reader, headers=headers, bearer=False, credential=False)
    assert response.status_code == 401
    challenge = response["WWW-Authenticate"]
    assert challenge == (
        f'Bearer resource_metadata="http://localhost:8090/.well-known/oauth-protected-resource{MOUNT}"'
    )
    assert "error=" not in challenge
    assert response.content == b""


@pytest.mark.spec("req-mcp-route-2")
def test_bearer_reaches_the_operation_as_the_human(reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    real = protocol.handle

    def spy(request: Any, body: bytes, **kwargs: Any) -> Any:
        seen["user"] = request.user
        seen["kind"] = request.tap_credential.kind
        return real(request, body, **kwargs)

    monkeypatch.setattr(protocol, "handle", spy)
    assert rpc(reader, "tools/list").status_code == 200
    assert seen == {"user": reader, "kind": "oauth_bearer"}


@pytest.mark.spec("req-mcp-route-2")
def test_an_idp_jwt_credential_reaches_the_operation_as_the_human(reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Core's idp_jwt kind (Teleport MCP access, unified-systems-com/tap#1991) is accepted on this route."""
    seen: dict[str, Any] = {}
    real = protocol.handle

    def spy(request: Any, body: bytes, **kwargs: Any) -> Any:
        seen["user"] = request.user
        seen["kind"] = request.tap_credential.kind
        return real(request, body, **kwargs)

    monkeypatch.setattr(protocol, "handle", spy)
    assert rpc(reader, "tools/list", kind="idp_jwt").status_code == 200
    assert seen == {"user": reader, "kind": "idp_jwt"}


@pytest.mark.spec("req-mcp-tools-7")
def test_an_idp_jwt_credential_without_a_ceiling_is_a_wiring_fault(reader: Any) -> None:
    """The no-ceiling check holds for the new kind too: never "unlimited"."""
    assert rpc(reader, "tools/list", kind="idp_jwt", scopes=None).status_code == 500


@pytest.mark.spec("req-mcp-route-3")
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "OPTIONS"])
def test_only_post_is_routed(reader: Any, method: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _forbid_handler(monkeypatch)
    response = call_route(
        method,
        user=reader,
        headers={"Origin": "https://app.example", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 405
    assert not any(name.lower().startswith("access-control-") for name in response.headers)


@pytest.mark.spec("req-mcp-route-3")
@OAUTH_ON
def test_get_without_a_token_is_405_with_no_challenge_or_audit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from tap_auth import audit as auth_audit

    _forbid_handler(monkeypatch)
    caplog.set_level(logging.DEBUG)
    response = call_route("GET", user=None, bearer=False, credential=False)
    assert response.status_code == 405
    assert not response.has_header("WWW-Authenticate")
    assert not [r for r in caplog.records if getattr(r, "message_code", None) == auth_audit.MESSAGE_CODE]


@pytest.mark.spec("req-mcp-route-3")
def test_no_response_carries_cors_headers(reader: Any, route_config: Any) -> None:
    route_config.value = {"tools": [], "allowed_origins": ["https://app.example"]}
    body, headers = message("tools/list")
    for extra in ({}, {"Origin": "https://app.example"}, {"Origin": "https://evil.example"}):
        response = call_route(body=body, user=reader, headers={**headers, **extra})
        assert not any(name.lower().startswith("access-control-") for name in response.headers)


@pytest.mark.spec("req-mcp-route-4")
@OAUTH_ON
@pytest.mark.parametrize("credential", ["bearer", "none", "session"])
def test_off_is_not_found_whatever_the_credential(
    reader: Any, switch: Switch, credential: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    switch.on = False
    _forbid_handler(monkeypatch)
    body, headers = message("tools/list")
    if credential == "bearer":
        response = call_route(body=body, user=reader, headers=headers)
    elif credential == "session":
        response = call_route(body=body, user=reader, headers=headers, bearer=False, credential=False)
    else:
        response = call_route(body=body, user=None, headers=headers, bearer=False, credential=False)
    assert response.status_code == 404
    assert not response.has_header("WWW-Authenticate")


class TestCheckOrder:
    """The stated order: switch 404, method 405, credential 401, configuration 404, ceiling 500, Origin 403."""

    pytestmark = pytest.mark.spec("req-mcp-protocol-3")

    @OAUTH_ON
    def test_credential_before_configuration(self, route_config: Any) -> None:
        route_config.value = None
        body, headers = message("tools/list")
        response = call_route(body=body, user=None, headers=headers, bearer=False, credential=False)
        assert response.status_code == 401

    def test_configuration_before_ceiling_and_origin(self, reader: Any, route_config: Any) -> None:
        route_config.value = None
        body, headers = message("tools/list")
        response = call_route(
            body=body, user=reader, headers={**headers, "Origin": "https://evil.example"}, scopes=None
        )
        assert response.status_code == 404

    def test_ceiling_before_origin(self, reader: Any) -> None:
        body, headers = message("tools/list")
        response = call_route(
            body=body, user=reader, headers={**headers, "Origin": "https://evil.example"}, scopes=None
        )
        assert response.status_code == 500

    def test_origin_before_body(self, reader: Any) -> None:
        response = call_route(body=b"{not json", user=reader, headers={"Origin": "https://evil.example"})
        assert response.status_code == 403
