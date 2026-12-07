"""TAP MCP plugin: the Model Context Protocol endpoint at ``POST /api/mcp/``.

Spec: specs/spec-mcp-v0.md. One bearer-only ``tap_api`` route that speaks MCP (revisions 2026-07-28 and
2025-11-25) and hands each tool listing and call to ``tap_ai.registry`` as the token's human. It owns no
tools, no tokens, no data and no pages.
"""
