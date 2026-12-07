"""The route does all its work inside the request: nothing leaves it (unified-systems-com/tap#1804).

A bearer request's scope ceiling lives in the request's caller context and does not follow work that leaves the
request: a queued task, a scheduled run, or a thread started outside it. Such work would act with the human's
full capabilities, beyond the token's scopes. ``/api/mcp/`` is the first bearer mount, so until tap#1804 carries
the ceiling onto work records, the route must stay synchronous. These tests make that checkable rather than
remembered: the plugin imports no way to start work elsewhere, and a ``tools/call`` succeeds with thread
starts refused.
"""

from __future__ import annotations

import ast
import threading
from pathlib import Path
from typing import Any

import pytest
from tap_plugin.mcp.protocol import MODERN
from tap_plugin.mcp.tests.support import DESCRIBE, payload, rpc

PACKAGE = Path(__file__).resolve().parents[1]

#: Modules whose import would give the route a way to start work outside the request.
OFF_REQUEST = (
    "threading",
    "concurrent",
    "multiprocessing",
    "asyncio",
    "subprocess",
    "tap_cares.services",
    "tap_cares.parallel_import",
)


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_the_route_imports_no_way_to_start_work_elsewhere() -> None:
    offenders = {
        f"{path.relative_to(PACKAGE)}: {name}"
        for path in PACKAGE.rglob("*.py")
        if "tests" not in path.relative_to(PACKAGE).parts
        for name in _imports(path)
        if any(name == banned or name.startswith(banned + ".") for banned in OFF_REQUEST)
    }
    assert offenders == set()


def test_a_tool_call_starts_no_thread(reader: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: threading.Thread) -> None:
        raise AssertionError(f"a thread was started during a bearer request: {self.name}")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    response = rpc(reader, "tools/call", {"name": DESCRIBE, "arguments": {}}, revision=MODERN)
    assert response.status_code == 200
    assert payload(response)["result"].get("isError") is not True
