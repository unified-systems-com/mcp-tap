"""Tools from the registry, mapped to MCP (req-mcp-tools).

Every listing and call goes through ``tap_ai.registry`` as the request's bound caller, whose ``scope_ceiling`` is
the one place the token's scopes reach the registry. This module adds only the install's ``tools`` list as the
outer bound (``listed=``), rechecked on every request so a tool no longer registered is dropped before the
registry sees the list (req-mcp-configuration-6). A write tool is carried like a read tool once the install lists
it (req-mcp-write-tools): the install's list is the switch, and this module adds no class check of its own. The
registry makes every decision about identity, capability and scope, and writes the one ``tap_ai.tool_call``
record per call (req-mcp-audit).

Mapping (the MCP tools contract, both revisions): a registry tool becomes ``name``, ``description``,
``inputSchema``, ``outputSchema`` and ``annotations``, the hints its registry class gives. A successful call becomes ``structuredContent`` holding the output, plus
one ``text`` block of the same output as JSON. A call that ran and failed becomes ``isError: true`` with a
``text`` explanation. Only an unknown tool, the ``ai.delegate`` gate, a missing actor and the step-up are
JSON-RPC errors.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Final

from mcp_types.jsonrpc import INVALID_PARAMS, INVALID_REQUEST
from tap_plugin.mcp.replies import RpcError

from tap_ai import registry
from tap_ai.errors import ErrorCode, ToolError
from tap_grid.caller_context import CallerContext

ADAPTER: Final = "mcp"

#: Refusals answered as a JSON-RPC error rather than an ``isError`` result: the tool was not found or the caller
#: may not call it, so nothing ran.
_NOT_RUN: Final[frozenset[ErrorCode]] = frozenset(
    {ErrorCode.CAPABILITY_DENIED, ErrorCode.MISSING_ACTOR, ErrorCode.INACTIVE_ACTOR}
)


def listable(configured: Iterable[str]) -> list[str]:
    """The configured names still registered, in configured order (req-mcp-configuration-6)."""
    held = {tool.name for tool in registry.all_tools()}
    return [name for name in configured if name in held]


def tool_annotations(tool: registry.Tool) -> dict[str, bool]:
    """The MCP tool annotations for ``tool``'s registry class (req-mcp-write-tools-3).

    Hints for the client's own prompts, never a control: the registry authorizes every call whatever a client
    does with them. A ``read`` tool is ``readOnlyHint``. A ``write`` tool is not, and is ``destructiveHint``
    because the registry's class does not say whether a write can remove anything, so the cautious hint is the
    honest one. Neither reaches outside this install, so ``openWorldHint`` is false for both.
    """
    read_only = tool.tool_class is registry.ToolClass.READ
    return {"readOnlyHint": read_only, "destructiveHint": not read_only, "openWorldHint": False}


def list_tools(caller: CallerContext, configured: Iterable[str]) -> list[dict[str, Any]]:
    """The MCP tool entries ``caller`` may see: the registry's disclosure set within the install's list."""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.input_schema,
            "outputSchema": tool.output_schema,
            "annotations": tool_annotations(tool),
        }
        for tool in registry.list_tools(caller, listed=listable(configured))
    ]


def step_up_challenge(scopes: Iterable[str]) -> str:
    """RFC 6750 §3.1's step-up challenge, naming only the missing scopes (req-mcp-security)."""
    return f'Bearer error="insufficient_scope", scope="{" ".join(scopes)}"'


def call_tool(
    caller: CallerContext, configured: Iterable[str], name: str, arguments: dict[str, Any], *, client: str
) -> dict[str, Any]:
    """Call ``name`` through the registry and return the MCP ``tools/call`` result (revision-neutral).

    Raises:
        RpcError: an unknown tool (``INVALID_PARAMS`` with the ``known`` list), a caller refused before anything
            ran (``INVALID_REQUEST``, naming only what the registry named), or a step-up (``403`` with the
            ``insufficient_scope`` challenge).
    """
    try:
        output = registry.call(
            name, arguments, caller=caller, adapter=ADAPTER, listed=listable(configured), client=client
        )
    except ToolError as exc:
        refusal = exc.as_dict()["error"]
        if exc.code is ErrorCode.UNKNOWN_TOOL:
            raise RpcError(INVALID_PARAMS, exc.message, data=refusal) from None
        if exc.code is ErrorCode.INSUFFICIENT_SCOPE:
            scopes = [str(s) for s in exc.details.get("scopes", [])]
            raise RpcError(
                INVALID_REQUEST,
                exc.message,
                status=403,
                data=refusal,
                headers={"WWW-Authenticate": step_up_challenge(scopes)},
            ) from None
        if exc.code in _NOT_RUN:
            raise RpcError(INVALID_REQUEST, exc.message, data=refusal) from None
        return {"content": [{"type": "text", "text": registry.encode(exc.as_dict())}], "isError": True}
    return {"content": [{"type": "text", "text": registry.encode(output)}], "structuredContent": output}
