# mcp-tap

The TAP MCP plugin (slug `mcp`). It serves the Model Context Protocol at `POST /api/mcp/` on a TAP
instance, carrying the read tools of TAP's `tap_ai` registry to agents (Claude Code first) that
authenticate with an OAuth bearer token issued by TAP itself.

Read first: `specs/spec-mcp-v0.md`. The code is in `tap_plugin/mcp/`:

- `api.py`: the one route and its check order (switch, method, credential, configuration, ceiling, `Origin`, body);
- `protocol.py`: parsing, revision selection (2026-07-28 and 2025-11-25), header checks, dispatch, outgoing validation;
- `tools.py`: listing and calling through `tap_ai.registry`, and the mapping to MCP results;
- `configuration.py` and `settings.py`: the required `tools` and `allowed_origins` settings, read live.

What lives elsewhere: tokens, the credential middleware and the failed-auth record are `tap_auth`'s; the mount
and the on/off switch are `tap_api`'s; the settings' storage (the `mcp` Receiver node and the RunConfiguration that
CONFIGURES it) and their live read are `tap_cares`'; every tool, its bounds and the per-call record are `tap_ai`'s.

Status: v0 route built on core's real mount, switch and route settings (tap#1807, tap#1816). The tests run the
plugin as an installed app; the one stub left in them is `tap_auth`'s resolved bearer credential. Conformance CI
and the real-client proof are not yet built.

Running the tests in a dev stack: the plugin must be an installed app, so name it in `TAP_PLUGINS` and put the
checkout (and `mcp-types`, if the venv lacks it) on `PYTHONPATH`:

```sh
scripts/dc exec -T -e TAP_PLUGINS=tap_plugin.mcp.apps.McpConfig \
  -e PYTHONPATH=/app/_dev-plugins/mcp:/tmp/mcpdeps web \
  uv run --no-sync pytest -n0 /app/_dev-plugins/mcp/tap_plugin/mcp/tests
```
