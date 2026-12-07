# mcp-tap

The TAP MCP plugin (slug `mcp`). It serves the Model Context Protocol at `POST /api/mcp/` on a TAP
instance, carrying the read tools of TAP's `tap_ai` registry to agents (Claude Code first) that
authenticate with an OAuth bearer token issued by TAP itself.

Read first: `specs/spec-mcp-v0.md`. The code is in `tap_plugin/mcp/`:

- `api.py`: the one route and its check order (switch, method, credential, configuration, ceiling, `Origin`, body);
- `protocol.py`: parsing, revision selection (2026-07-28 and 2025-11-25), header checks, dispatch, outgoing validation;
- `tools.py`: listing and calling through `tap_ai.registry`, and the mapping to MCP results;
- `configuration.py` and `settings.py`: the required `tools` and `allowed_origins` settings, read live.

What lives elsewhere: tokens, the credential middleware and the failed-auth record are `tap_auth`'s; the mount,
the on/off switch and the settings' storage are `tap_api`'s; every tool, its bounds and the per-call record are
`tap_ai`'s.

Status: v0 route built against stubs of three unmerged core pieces (the `tap_api` router hook and switch, the
`mcp` RunConfiguration, and `tap_auth`'s resolved credential in tests). Conformance CI and the real-client proof
are not yet built.
