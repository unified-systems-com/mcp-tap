# mcp-tap

The TAP MCP plugin (slug `mcp`). It serves the Model Context Protocol at `POST /api/mcp/` on a TAP
instance, carrying the tools of TAP's `tap_ai` registry that the install lists to agents (Claude Code first) that
authenticate with an OAuth bearer token issued by TAP itself, or, behind a front door such as Teleport MCP
access, with the front door's signed JWT (core's `idp_jwt` credential kind, configured in the boot record's
`auth.idp_jwt`).

It requires TAP core 0.10.0-rc.1 or later (`requires_tap` in `tap_plugin/mcp/tap-plugin.toml`): that is the
first core release whose registry holds a tool that writes, which this plugin serves once an install lists it.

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
cover, every capability the tool declares. Each tool declares its whole set (tap#1847, since core 0.7.1). Register the OAuth client
with a `--scope` for each capability the listed tools need: Claude Code sends no `scope`, so the client's default
scopes are what its token carries.

| Tool | Capabilities (scopes) | Notes |
| --- | --- | --- |
| `grid.schema.describe` | `grid.discover`, `grid.read` | |
| `grid.query.help` | `grid.discover` | |
| `grid.search.list`, `grid.search.describe` | `grid.read` | |
| `cares.run.inspect` | `grid.read` | One run per call |
| `plugins.list` | `plugins.read`, `grid.read` | |
| `grid.history.timeline` | `grid.read_history`, `grid.read` | Declares `grid.read_history` since core 0.7.1 (tap#1847) |
| `health.report` | `health.read` | Admin-only capability (`tap_admin`); owner ruling 2026-12-07, "Expose the health check through mcp" |
| `grid.query`, `grid.search.run` | `grid.read` | They page by cursor (tap#1851, since core 0.7.1; owner rulings Q21a, Q22a), each page but the last carrying `next_cursor` |

### Tools that write

Since core 0.10 the registry holds a tool that changes the grid, and this route serves it once the install's
`tools` setting names it (`req-mcp-write-tools`). Nothing lists it by default. The list is by name: a listed tool is served whatever its class, so review the
list when you upgrade core. List a tool that writes only where agents are
meant to write.

| Tool | Capabilities (scopes) | Notes |
| --- | --- | --- |
| `grid.grift.validate` | `grid.import_grift`, `grid.read` | Checks a GRIFT document and changes nothing |
| `grid.grift.submit` | `grid.import_grift`, `grid.read`, `grid.write`; `grid.delete` or `grid.purge` only for a document that removes something | Imports a GRIFT document as the person. A document that needs a scope the token lacks is answered `403` naming it |

The person must hold each capability as well as `ai.delegate`: a token's scopes narrow what the person holds and
never add to it. Register a client for writing with `--scope grid.import_grift --scope grid.read --scope
grid.write`, and add `--scope grid.delete` only if its documents are meant to remove things. Each tool entry
carries MCP annotations (`readOnlyHint`, `destructiveHint`), so a client can ask before it calls a tool that writes.

A dev or proof install that lists all of the read tools registers its client with `--scope grid.read --scope grid.discover
--scope grid.read_history --scope plugins.read --scope health.read`. Every tool runs synchronously inside the
request: none queues work (tap#1804).

## Switching the route on

Installing the plugin does not serve anything. Four things stand between an installed plugin and a route that
answers, and each one refuses until the one before it is done. Do them in this order. Paths below are in the
TAP core repository.

1. **Declare the bound values: `ai.bounds` in the boot profile.** `manage.py api_route on mcp` refuses while
   any of `requests_per_window`, `window_seconds`, `concurrent_calls` and `statement_timeout_ms` is unset,
   and nothing defaults them (`req-tap-ai-bounds`, `tap_ai/specs/spec-tap-ai-v0.md`). Set all four in the
   profile's top-level `ai.bounds` block (`req-boot-ai-section`, `specs/spec-tap-boot-v0.md`). Choose them
   for your instance. `boot/core_dev_agent.boot.json` shows the block, with the values a dev stack uses.
2. **Turn on the agent authorization server: `auth.agent_oauth` in the boot profile.** MCP clients get their
   bearer tokens from TAP's own OAuth server. While it is off, `manage.py register_oauth_client` refuses
   ("the agent authorization server is not enabled in this install's boot profile"), and no client can sign
   in. Its section needs `enabled: true`, the two token lifetimes and `signing_key_secret`, which names an
   install secret of kind `oidc_signing_key`. Mint that RSA key (2048 bits or more), place its envelope, and
   declare it in the profile's `secrets` list (`tap_auth/specs/spec-tap-auth-agent-oauth-v0.md`,
   `tap_auth/schemas/oidc_signing_key.schema.json`; the `provision-secrets` skill walks the placing).
   `boot/core_dev_agent.boot.json` is the worked example: its `secrets` entry carries the dev key's mint
   command.
3. **Save the route's settings: a `configurations` entry with `receiver: mcp`.** The settings are a run
   configuration of the `mcp` Receiver node (`req-mcp-configuration`, `specs/spec-mcp-v0.md`). Add one entry
   to the profile's `configurations` list with `receiver: "mcp"`, a fresh UUIDv7 `entity_id` that you never
   change, a `name`, `enabled: true`, and `settings` holding `tools` (the names to list, from the table
   above) and `allowed_origins` (`[]` allows no browser origin) (`req-tap-cares-runconfig-boot`,
   `tap_cares/specs/spec-tap-cares-run-configuration.md`). Then **run `manage.py boot`**, not only a
   restart. Boot reconciles the `mcp` Receiver node and applies the entry by its `entity_id`; a restart does
   neither, and settings saved before the node exists are refused. Restart the web process after boot, too:
   it reads `ai.bounds` and `auth.agent_oauth` when it starts.
4. **Switch the route on: `manage.py api_route on mcp`.** The switch is `tap_api`'s
   (`tap_api/specs/spec-tap-api-v0.md`). It runs this plugin's preflight first and names anything still
   missing: an unset bound, or a missing configuration or field. `api_route off mcp` turns it off again on
   the next request.

Then register each agent client with `manage.py register_oauth_client --name <who> --redirect-uri <uri>
--scope <capability> ...`, with one `--scope` per capability the listed tools need (the table above). For
Claude Code run with `--callback-port <port>`, register both `http://localhost:<port>/callback` and
`http://127.0.0.1:<port>/callback`. Then `claude mcp add --transport http --client-id <id> --callback-port
<port> tap <origin>/api/mcp/`. The route needs no settings edit to pick up a changed `tools` list: it reads
the configuration on every request, so a change applied by boot takes effect on the next call.

Running the tests in a dev stack: the plugin must be an installed app, so name it in `TAP_PLUGINS` and put the
checkout (and `mcp-types`, if the venv lacks it) on `PYTHONPATH`:

```sh
scripts/dc exec -T -e TAP_PLUGINS=tap_plugin.mcp.apps.McpConfig \
  -e PYTHONPATH=/app/_dev-plugins/mcp:/tmp/mcpdeps web \
  uv run --no-sync pytest -n0 /app/_dev-plugins/mcp/tap_plugin/mcp/tests
```
