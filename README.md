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
plugin as an installed app; the one stub left in them is `tap_auth`'s resolved bearer credential. The real-client
proof passed on a dev stack on 2026-12-07: Claude Code signed in through TAP's OAuth and called
`grid.schema.describe` over `/api/mcp/`, recorded as `tap_ai.tool_call` with adapter `mcp`. The every-tool proof
followed the same day on core main after tap#1851: listed with all ten tools below, Claude Code, signed in as a human,
called each one over MCP, and each call was recorded. A `grid.query` over 31 nodes came back in two pages, the
second without `next_cursor`. That grid held no stored Search, so `grid.search.run` was called and refused
`not_found`. The MCP conformance-suite lane (`req-mcp-conformance`) is not yet built; plugin CI runs on every PR.

## Which tools to list

The route serves only the tools its `tools` setting names, and a call also needs the human to hold, and the token to
cover, every capability the tool declares. Each tool declares its whole set from core 0.7.1 (tap#1847). Register the OAuth client
with a `--scope` for each capability the listed tools need: Claude Code sends no `scope`, so the client's default
scopes are what its token carries.

| Tool | Capabilities (scopes) | Notes |
| --- | --- | --- |
| `grid.schema.describe` | `grid.discover`, `grid.read` | |
| `grid.query.help` | `grid.discover` | |
| `grid.search.list`, `grid.search.describe` | `grid.read` | |
| `cares.run.inspect` | `grid.read` | One run per call |
| `plugins.list` | `plugins.read`, `grid.read` | |
| `grid.history.timeline` | `grid.read_history`, `grid.read` | Needs core 0.7.1 (tap#1847) |
| `health.report` | `health.read` | Admin-only capability (`tap_admin`); owner ruling 2026-12-07, "Expose the health check through mcp" |
| `grid.query`, `grid.search.run` | `grid.read` | List them only on core 0.7.1 or later: they page by cursor from there (tap#1851; owner rulings Q21a, Q22a), each page but the last carrying `next_cursor`. This plugin's floor is 0.7.0, where they do not page |

A dev or proof install on core 0.7.1 or later that lists all of them registers its client with `--scope grid.read --scope grid.discover
--scope grid.read_history --scope plugins.read --scope health.read`. Every tool runs synchronously inside the
request: none queues work (tap#1804).

Running the tests in a dev stack: the plugin must be an installed app, so name it in `TAP_PLUGINS` and put the
checkout (and `mcp-types`, if the venv lacks it) on `PYTHONPATH`:

```sh
scripts/dc exec -T -e TAP_PLUGINS=tap_plugin.mcp.apps.McpConfig \
  -e PYTHONPATH=/app/_dev-plugins/mcp:/tmp/mcpdeps web \
  uv run --no-sync pytest -n0 /app/_dev-plugins/mcp/tap_plugin/mcp/tests
```
