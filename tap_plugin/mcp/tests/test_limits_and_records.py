"""Body limit, records and the token never echoed (req-mcp-body-limit, req-mcp-audit, req-mcp-security)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from django.conf import settings as django_settings
from django.test import override_settings
from tap_plugin.mcp.tests.support import (
    _LEAK_CANARY,
    CLIENT_ID,
    DESCRIBE,
    ECHO,
    SETTINGS_READ_AS_CALLER,
    Ran,
    call_route,
    message,
    rpc,
)

from tap_ai import audit

pytestmark = pytest.mark.django_db

SITE_LIMIT = 2_621_440


def _records(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [r.message_data for r in caplog.records if getattr(r, "message_code", None) == audit.MESSAGE_CODE]  # type: ignore[attr-defined]


@pytest.mark.spec("req-mcp-body-limit-1")
@pytest.mark.parametrize("debug", [True, False])
def test_over_the_site_limit_is_413_with_no_body(reader: Any, ran: Ran, debug: bool) -> None:
    assert getattr(django_settings, "DATA_UPLOAD_MAX_MEMORY_SIZE", SITE_LIMIT) == SITE_LIMIT
    body, headers = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    padded = body[:-1] + ',"pad":"' + "x" * SITE_LIMIT + '"}'
    with override_settings(DEBUG=debug):
        response = call_route(body=padded, user=reader, headers=headers)
    assert response.status_code == 413
    assert response.content == b""
    assert ran.names == []


@pytest.mark.spec("req-mcp-audit-1")
class TestOneCallOneRecord:
    @pytest.mark.parametrize(
        ("name", "scopes", "user_fixture", "tool", "error_code"),
        [
            (ECHO, None, "reader", ECHO, None),
            ("mcp_test.unlisted", None, "reader", "mcp_test.unlisted", "unknown_tool"),
            ("no.such.tool", None, "reader", "<unknown>", "unknown_tool"),
            pytest.param(ECHO, None, "viewer", ECHO, "capability_denied", marks=SETTINGS_READ_AS_CALLER),
            (DESCRIBE, ("grid.read",), "reader", DESCRIBE, "insufficient_scope"),
        ],
    )
    def test_each_call_writes_exactly_one_record(
        self,
        request: pytest.FixtureRequest,
        caplog: pytest.LogCaptureFixture,
        name: str,
        scopes: Any,
        user_fixture: str,
        tool: str,
        error_code: str | None,
    ) -> None:
        user = request.getfixturevalue(user_fixture)
        caplog.set_level(logging.INFO, logger=audit.__name__)
        kwargs = {"scopes": scopes} if scopes is not None else {}
        arguments = {"word": "hi"} if name == ECHO else {}
        rpc(user, "tools/call", {"name": name, "arguments": arguments}, **kwargs)
        (record,) = _records(caplog)
        assert record["adapter"] == "mcp"
        assert record["tool"] == tool
        assert record["actor"] == user.username
        assert record["client"] == CLIENT_ID
        assert record["outcome"] == ("ok" if error_code is None else "error")
        assert record["error_code"] == error_code

    def test_a_listing_writes_none(self, reader: Any, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=audit.__name__)
        rpc(reader, "tools/list")
        assert _records(caplog) == []


def _exercise(reader: Any) -> list[Any]:
    """A spread of served, refused and failed requests, each carrying the canary bearer token."""
    responses = [
        rpc(reader, "server/discover"),
        rpc(reader, "tools/list"),
        rpc(reader, "tools/call", {"name": ECHO, "arguments": {"word": "hi"}}),
        rpc(reader, "tools/call", {"name": "no.such.tool", "arguments": {}}),
        rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}}, scopes=("grid.read",)),
        rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {"bogus": 1}}),
        call_route(body=b"{not json", user=reader),
        call_route(body=message("tools/list")[0], user=reader, headers={"Origin": "https://evil.example"}),
        call_route("GET", user=reader),
    ]
    return responses


@pytest.mark.spec("req-mcp-audit-2")
def test_the_plugin_logs_nothing_at_info_and_nothing_secret_at_debug(
    reader: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _exercise(reader)
    mine = [r for r in caplog.records if r.name.startswith("tap_plugin.mcp")]
    assert [r for r in mine if r.levelno >= logging.INFO] == []
    body, _ = message("tools/call", {"name": ECHO, "arguments": {"word": "hi"}})
    for record in mine:
        text = record.getMessage()
        assert _LEAK_CANARY not in text
        assert body not in text


@pytest.mark.spec("req-mcp-security-1")
def test_token_never_echoed(reader: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    for response in _exercise(reader):
        assert _LEAK_CANARY.encode() not in response.content
        for name, value in response.headers.items():
            assert _LEAK_CANARY not in value, name
    for record in caplog.records:
        assert _LEAK_CANARY not in record.getMessage()
        assert _LEAK_CANARY not in repr(getattr(record, "message_data", ""))
