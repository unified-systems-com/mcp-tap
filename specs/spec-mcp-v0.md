# MCP Plugin Specification

**The MCP plugin is TAP's Model Context Protocol endpoint. One bearer-only route at `POST /api/mcp/` speaks
MCP and hands each tool listing and tool call to TAP's `tap_ai` tool registry, as the person whose OAuth token
made the request. It owns no tools, no tokens, no data and no pages. It is the wire between remote agents and
tools TAP already has.**

## Plugin Identity

| Row | Value |
| --- | --- |
| Slug | `mcp` |
| Display name | TAP MCP |
| Description | The Model Context Protocol endpoint at `/api/mcp/`, carrying `tap_ai` registry tools to OAuth-authenticated agents. |
| Kind | Leaf plugin. It consumes core's `tap_api` (the route mount and on/off switch), `tap_auth` (OAuth bearer credentials) and `tap_ai` (the tool registry). Remote MCP clients consume it, Claude Code first. No plugin depends on it. |

This plugin ships no TAP-managed types: no models, no edges and no seed data. So it declares no default
dimensions, has no `dcom` stance, and needs no model catalog.

## Philosophy

TAP's tools are defined once, in `tap_ai`'s registry: names, input and output schemas, declared
capabilities, bounds and the per-call record. The in-container `manage.py agent_tools` CLI is one door onto
that registry. This plugin is the second door, for agents outside the perimeter, and it is deliberately only
a door. It does not re-implement a tool, read or issue a token, or keep anything about a request beyond the
records core already writes. That keeps the next protocol a new door rather than a core change ("core ships
no transports", owner ruling 2025-11-25; owner ruling Q6, 2026-12-03).

The shape follows a run of owner rulings made on 2026-12-06:
- MCP is an ordinary `tap_api` plugin route, not a receiver (l1), at the root of the app's mount,
  `/api/mcp/` (f, m).
- Authentication is `tap_auth`'s, through the agreed resolver and route-credential contracts on
  unified-systems-com/tap#1766.
- Messages are typed and validated by `mcp-types`, and the dispatch is written here by hand. The full `mcp` SDK
  and `django-stateless-mcp` were both measured and declined (Q6).
- Two protocol revisions are served, 2026-07-28 and the 2025-11-25 handshake, because Claude Code uses the
  newer one only in sessions with its newer runtime switched on (Q6c amending D2).

**Three states, never two.** For every tool, a caller is one of three things:
- listed: on the install's `tools`, held by the person, and covered by the token;
- step-up: on the list and held by the person, but not covered by the token's scopes;
- absent: everything else.
Only the first is shown, and only the second gets a named refusal (`req-mcp-tools`).

**Residual risks are core's, cited not restated.** A `module`-mode Search and a plugin tool can each run
their own code outside policy (owner rulings Q30d and Q39b; `spec-tap-cares-receiver.md`, "Named residual
risk"). The install's `tools` list is the operator's check on what remote agents can reach (Q27, Q39b, Q16).
This plugin adds no other guard.

**Provenance markers.**
- Observed (measured 2026-12-06 in a TAP stack, `TAP_FIPS_MODE=1`, OpenSSL 4.0.4): `mcp-types` 2.3.0
  requires only `pydantic` and `typing-extensions`, never imports `mcp`, and carries the JSON-RPC envelopes,
  error codes, version registry and per-version validators.
- Documented, read 2026-12-06 but not run here:
  - Claude Code's revision selection and its pre-registered client flags (code.claude.com/docs/en/mcp);
  - the MCP security best practices (modelcontextprotocol.io, 2026-07-28 revision);
  - the conformance suite's and the Inspector CLI's flags (github.com/modelcontextprotocol).
- Designed (not yet built): everything under Implementation below.

**Prior art, from the authoring review** (create-plugin-spec Phase B):
- the MCP specification;
- the official MCP Python SDK, from which only the types are borrowed;
- `django-stateless-mcp`, from which the habits of POST-only and refusing streams under WSGI are borrowed,
  not the dependency;
- GitHub's remote MCP server, whose scope-narrowed tool list matches Q72a;
- the published OAuth-discovery guides, which confirm the `401` → RFC 9728 → authorization-server path;
- the MCP security best practices, which give the audience and scope-minimisation rules in
  `req-mcp-security`.

## Goals

| # | Name | Description |
| :---: | --- | --- |
| 1 | One Door, No Duplicates | Every tool comes from `tap_ai`'s registry; this plugin defines none and re-implements none. |
| 2 | As The Person, No More | Every call runs as the token's human, bounded by their live capabilities and the token's scopes. |
| 3 | The Operator Chooses | Only the tools an install lists are reachable, and nothing serves until its settings are stated. |
| 4 | Conformant, Checked From Outside | The MCP project's own conformance suite and Inspector exercise the route in CI, for both revisions. |
| 5 | Nothing Held Open | One JSON reply per POST: no stream, no session, no state between requests. |

## Requirements

| RID | Name | Status | Notes |
| --- | --- | :---: | --- |
| req-mcp-route | [The Route](#the-route) | Proposed | `POST /api/mcp/`, the mount root, accepting OAuth bearer only (f, m, contract 2) |
| req-mcp-configuration | [Operator Settings](#operator-settings) | Proposed | `tools` and `allowed_origins` on the `mcp` RunConfiguration, required, read live (Q16, origins ruling, tap-api Q7) |
| req-mcp-transport-checks | [Origin And Header Checks](#origin-and-header-checks) | Proposed | Present-unlisted `Origin` → `403`; header/body mismatch → `400` |
| req-mcp-protocol | [Two Revisions, One Reply](#two-revisions-one-reply) | Proposed | 2026-07-28 and 2025-11-25 through `mcp-types`; no stream, no session (Q6, Q6c, D2) |
| req-mcp-tools | [Tools From The Registry](#tools-from-the-registry) | Proposed | List and call through `tap_ai.registry` as the human with the token's scopes; step-up `403` |
| req-mcp-audit | [Recorded By Core](#recorded-by-core) | Proposed | `tap_ai.tool_call` (adapter `"mcp"`) and `tap_auth.auth_failed`; nothing plugin-side |
| req-mcp-body-limit | [Site-Wide Body Limit](#site-wide-body-limit) | Proposed | No MCP-specific limit; the instance's 2,621,440 bytes, tested (Q14) |
| req-mcp-security | [Security Posture](#security-posture) | Proposed | No passthrough; the instance audience (Q8); scope-minimal challenges |
| req-mcp-conformance | [Outside Conformance](#outside-conformance) | Proposed | Official conformance suite and Inspector CLI in CI, both revisions (Q13) |
| req-mcp-real-client | [A Real Client](#a-real-client) | Proposed | Claude Code end to end, after tap-auth's OAuth lands (X1, `req-tap-ai-mcp-3`) |
| req-mcp-streaming | [Streaming And Sessions](#backlog) | Backlog | SSE, resumable streams, `Mcp-Session-Id` (D2) |
| req-mcp-resources-prompts | [Resources And Prompts](#backlog) | Backlog | Not asked for |
| req-mcp-write-tools | [Write Tools](#backlog) | Backlog | Phase 1 is read-only (`req-ai-readonly-v0`) |
| req-mcp-endpoint-tokens | [Endpoint-Restricted Tokens](#backlog) | Backlog | Opt-in per-endpoint audience (owner ruling Q8c) |

---

### The Route
----
RID: `req-mcp-route`

Status: `Proposed`

The plugin is a Django app whose `get_api_router()` returns one Ninja router, which `tap_api` mounts at
`/api/mcp/` (the app label, verbatim; ruling f). That router has exactly one operation: `POST` at the mount
root (ruling m). Its auth is `tap_auth.ninja_auth.Accepts("oauth_bearer")`, so a session cookie never
reaches it and no CSRF check applies (contract 2, §4). By the time the operation runs, `tap_auth`'s
credential middleware has resolved the token: `request.user` is the token's human, and
`request.tap_credential` carries the client, scopes and credential handle (contract 2, §3). A request with no
token never reaches the operation. It is answered `401` with
`WWW-Authenticate: Bearer resource_metadata="<origin>/.well-known/oauth-protected-resource/api/mcp/"`, the
discovery path MCP clients follow (contract 2, A1).

#### Implementation

- `tap_plugin/mcp/api.py`: `router = Router(auth=Accepts("oauth_bearer"))`, plus one `@router.post("")`
  that takes `request: HttpRequest` and reads `request.body` itself. There is no Ninja body schema, because
  JSON-RPC sends every method to one URL (Phase C, approved Q14).
- `tap_plugin/mcp/apps.py`: `McpConfig.get_api_router()` returns `router`. `McpConfig.api_route_preflight()`
  reports a missing or incomplete configuration (`req-mcp-configuration`).
- Any other HTTP method on `/api/mcp/` is answered `405` by Ninja, because only `POST` is routed.
- While the operator switch is off (`manage.py api_route off mcp`, `tap_api`'s), the mount answers `404`,
  `tap_api`'s off answer.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-route-1 | Bearer Only | Proposed | With the mount on, a `POST /api/mcp/` carrying only a valid session cookie is answered `401` with the `resource_metadata` challenge above, and no handler code runs. | Contract 2, §4 step 5 and A1. |
| req-mcp-route-2 | Runs As The Token's Human | Proposed | A `POST /api/mcp/` with a valid bearer token reaches the operation with `request.user` equal to the token's human and `request.tap_credential.kind == "oauth_bearer"`. | Until tap-auth lands, a test stub sets both, per the resolver contract. |
| req-mcp-route-3 | POST Only | Proposed | `GET`, `PUT` and `DELETE` on `/api/mcp/` are answered `405`, and no handler code runs. | |
| req-mcp-route-4 | Off Means Not Found | Proposed | With the switch off, every request to `/api/mcp/` is answered `404`, whatever credential it carries. | `tap_api`'s, cited. |

---

### Operator Settings
----
RID: `req-mcp-configuration`

Status: `Proposed`

The route's operator settings are one RunConfiguration that CONFIGURES the `mcp` Receiver node (owner ruling
via tap-api, Q7; `req-tap-api-route-switch-5`). The schema is declared by this plugin, and both fields are
required with no default:

- `tools`: the registered `tap_ai` tool names this install exposes over MCP (owner rulings Q27, Q16 "keep").
  An unknown name is refused when the configuration is written. `tools/list` shows the intersection of this
  list and what the registry allows the caller (`req-mcp-tools`).
- `allowed_origins`: the browser origins allowed to call the route (owner ruling, "origins ok"). An empty
  list is valid and allows no browser origin. It is a defence against DNS rebinding and browser
  cross-origin calls only; it does not approve agents, which is `tap_auth`'s client registry (D11, Q35a).

The settings are read live on every request: an edit takes effect on the next request, with no staging and no
reload (owner ruling 2026-12-06, accepting l1's drops for `/mcp`).

#### Implementation

- `tap_plugin/mcp/configuration.py`: `CONFIG_SCHEMA`, a JSON Schema in which both fields are required.
  `tools` is an array of strings, and a validator rejects any name `tap_ai.registry` does not hold.
  `allowed_origins` is an array of origin strings (`scheme://host[:port]`, no path).
- `api_route_preflight()` returns the missing pieces (no configuration, or a required field absent), so
  `manage.py api_route on mcp` refuses until the configuration is saved.
- Dev and demo boot profiles (`configurations` section): `tools: ["grid.schema.describe"]`,
  `allowed_origins: []`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-configuration-1 | Nothing Serves Unconfigured | Proposed | With no saved configuration, or one missing `tools` or `allowed_origins`, `manage.py api_route on mcp` refuses and names each missing field. | |
| req-mcp-configuration-2 | Unknown Tool Refused | Proposed | Writing a configuration whose `tools` names a tool the registry does not hold is refused, naming that tool; nothing is saved. | Q16a. |
| req-mcp-configuration-3 | Live Edits | Proposed | With the route serving, removing a tool from `tools` makes the next `tools/list` omit it and the next `tools/call` of it answer as an unknown tool, with no reload. | l1. |

---

### Origin And Header Checks
----
RID: `req-mcp-transport-checks`

Status: `Proposed`

These are the route's own checks, made before any JSON-RPC dispatch. They inherit
`req-tap-cares-receiver-mcp-5` and `-6` from the receiver spec, where MCP's contract was kept until this
spec existed.

- A request whose `Origin` header is present and not in `allowed_origins` is answered `403`. A request with
  no `Origin` header, as Claude Code and every command-line agent sends, goes on to dispatch.
- A request whose `MCP-Protocol-Version`, `Mcp-Method` or `Mcp-Name` header disagrees with the JSON-RPC body
  is answered `400`. That means a different revision, a different method, or a different tool name.

#### Implementation

`tap_plugin/mcp/transport.py`: `check_origin(request, allowed)` and `check_headers(request, message)` run in
that order. The `400` body is a JSON-RPC error carrying `mcp_types.jsonrpc.HEADER_MISMATCH`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-transport-checks-1 | Unlisted Origin Refused | Proposed | With `allowed_origins: []`, a valid-token request carrying `Origin: https://evil.example` is answered `403` and no tool runs; the same request with no `Origin` is served. | |
| req-mcp-transport-checks-2 | Listed Origin Served | Proposed | With `allowed_origins: ["https://app.example"]`, a valid-token request from that origin is served. | |
| req-mcp-transport-checks-3 | Headers Agree With The Body | Proposed | A request whose `Mcp-Method` header says `tools/list` but whose body is `tools/call` is answered `400` and no tool runs; agreeing headers are served. | |

---

### Two Revisions, One Reply
----
RID: `req-mcp-protocol`

Status: `Proposed`

The route speaks two MCP revisions and no other (owner ruling Q6c, amending D2):

| Revision | Methods |
| --- | --- |
| 2026-07-28 | `server/discover`, `tools/list`, `tools/call`; the revision named on each request |
| 2025-11-25 | `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call` |

Every message is parsed and validated with `mcp-types` for its revision, and the dispatch is written in this
plugin (owner ruling Q6). Each POST gets one JSON reply. There is no server-sent event stream and no
`Mcp-Session-Id`, on either revision (D2).

#### Implementation

- `tap_plugin/mcp/protocol.py`:
  - parse the body as one JSON-RPC message with `mcp_types.jsonrpc` (a batch, or anything unparseable, gets
    `PARSE_ERROR` or `INVALID_REQUEST`);
  - determine the revision from the message's own version field (2026-07-28) or the `MCP-Protocol-Version`
    header (2025-11-25);
  - validate with `mcp_types.methods.validate_client_request` / `validate_client_notification` for that
    revision.
- Fixed server facts answer `server/discover`, `initialize` and `ping`. `notifications/initialized` is
  answered `202` with no body.
- A method neither revision defines gets `METHOD_NOT_FOUND`. A revision outside the two gets
  `UNSUPPORTED_PROTOCOL_VERSION`.
- Dependency: `mcp-types` pinned to an exact version in `pyproject.toml`. Its only requirements, `pydantic`
  and `typing-extensions`, are already in TAP's lock.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-protocol-1 | Modern Revision | Proposed | A 2026-07-28 `server/discover` gets one JSON reply naming the server and its tools capability; `tools/list` and `tools/call` work with no prior handshake. | |
| req-mcp-protocol-2 | Handshake Revision | Proposed | A 2025-11-25 `initialize` gets a reply naming 2025-11-25; `notifications/initialized` gets `202` with no body; `ping` gets an empty result; `tools/list` and `tools/call` follow. | |
| req-mcp-protocol-3 | Nothing Else | Proposed | A request naming revision 2025-06-18 gets `UNSUPPORTED_PROTOCOL_VERSION`; an unknown method gets `METHOD_NOT_FOUND`; a JSON-RPC batch gets `INVALID_REQUEST`. | |
| req-mcp-protocol-4 | No Stream, No Session | Proposed | No response carries `Content-Type: text/event-stream` or an `Mcp-Session-Id` header, on either revision. | D2. |

---

### Tools From The Registry
----
RID: `req-mcp-tools`

Status: `Proposed`

`tools/list` and `tools/call` go only through `tap_ai.registry`, as `request.user`, passing the token's scopes
from `request.tap_credential` (owner rulings Q72a and j; `req-tap-ai-mcp-1`, `-7`, `-9`). The registry checks,
once at the top of each call, that the human holds `ai.delegate` and the tool's whole declared capability set,
and that the token's scopes cover it. This plugin adds the install's `tools` list as the outer bound. The set
`tools/list` shows, the set `tools/call` runs, and the `known` list of an unknown-tool error are the same
set. A listed tool the human holds but the token does not cover is the one named exception: it is answered
`403` with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<missing>"`, the RFC 6750 step-up the
MCP authorization specification adopts. The first tool is `grid.schema.describe` (owner ruling Q4).

#### Implementation

- `tap_plugin/mcp/tools.py`: `list_tools(request, configured)` and `call_tool(request, configured, name,
  arguments)` call `tap_ai.registry` with `adapter="mcp"`, `caller` the request's caller context,
  `client=request.tap_credential.client_id` and `scopes=request.tap_credential.scopes`.
- The registry's `TAP_AI_BOUNDS` must be set before the route serves (`req-tap-ai-bounds`).
  `api_route_preflight()` reports them unset. Their values are brought to the owner before the
  real-client proof.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-tools-1 | Listing Is The Intersection | Proposed | `tools/list` shows exactly the configured tools whose whole declared capability set the human holds and the token's scopes cover; nothing for a human without `ai.delegate`. | `req-tap-ai-mcp-7`. |
| req-mcp-tools-2 | Step-Up Named | Proposed | With a human holding `grid.discover` and a token without it, `tools/call` of `grid.schema.describe` is answered `403` with `insufficient_scope` and `scope="grid.discover"`, and the tool does not run. | `req-tap-ai-mcp-9`. |
| req-mcp-tools-3 | Unknown Is Unknown | Proposed | A tool not in `tools`, a tool the human lacks, and an unregistered name each get the same unknown-tool error, with the same `known` list. | One disclosure set. |
| req-mcp-tools-4 | Bounds Required | Proposed | With `TAP_AI_BOUNDS` unset, `api_route on mcp` refuses, naming it. | `req-tap-ai-bounds`. |

---

### Recorded By Core
----
RID: `req-mcp-audit`

Status: `Proposed`

Each `tools/call` is recorded by `tap_ai`'s existing one-record-per-call `tap_ai.tool_call` log, written
because the route calls the registry as adapter `"mcp"`. A refused credential is recorded by `tap_auth`'s
`tap_auth.auth_failed` log. The plugin writes no record and no log line of its own (owner ruling 2026-12-06,
via mcp-build-support).

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-audit-1 | One Call, One Record | Proposed | One `tools/call` produces exactly one `tap_ai.tool_call` record, naming adapter `mcp`, the tool, the human, the client and the outcome; a `tools/list` produces none. | |
| req-mcp-audit-2 | No Plugin Records | Proposed | No logger under `tap_plugin.mcp` writes at INFO or above during a served request. | |

---

### Site-Wide Body Limit
----
RID: `req-mcp-body-limit`

Status: `Proposed`

The route has no body limit of its own in v0 (owner ruling Q14, on mcp-build-support's proposal). It relies
on the instance's site-wide limit of 2,621,440 bytes, enforced in two places:
- nginx `client_max_body_size`, from `TAP_NGINX_CLIENT_MAX_BODY_SIZE`;
- Django `DATA_UPLOAD_MAX_MEMORY_SIZE`, which governs the `request.body` this route reads.

Real `input_bytes` are measured from the `tap_ai.tool_call` log once Claude Code uses the route. Any tighter
value is brought to the owner on that evidence.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-body-limit-1 | Over The Limit Refused | Proposed | A valid-token `POST /api/mcp/` whose body exceeds `DATA_UPLOAD_MAX_MEMORY_SIZE` is refused `413`, and no tool runs. | |

---

### Security Posture
----
RID: `req-mcp-security`

Status: `Proposed`

This follows the MCP security best practices (2026-07-28 revision) as they apply to a stateless, read-only
server that accepts tokens from its own authorization server:

- **No token passthrough.** The route never reads, forwards or logs the bearer token. It sees only
  `request.tap_credential`.
- **The instance audience.** A token issued for `<origin>/api/` is accepted here, and on every other `/api`
  bearer route (owner ruling Q8; contract amendments AUD1–AUD6). The human's live capabilities and the
  token's scopes are the boundary. A token issued for another server or instance is refused.
- **Minimal scope challenges.** A step-up challenge names only the missing scopes, never the whole catalogue
  (`req-mcp-tools-2`).
- **Not applicable, and why:**
  - state-handle hijacking: no handles and no sessions (`req-mcp-protocol-4`);
  - confused deputy and stdio proxying: this is not a proxy;
  - SSRF and client-metadata trust: client registration is `tap_auth`'s, and CIMD is off until step 3.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-security-1 | Token Never Echoed | Proposed | A request with a known token value produces no log record, response body or header containing that value. | |
| req-mcp-security-2 | Foreign Audience Refused | Proposed | A token whose stored resource is not `<origin>/api/` is refused at `/api/mcp/` with `401` `invalid_token`. | Exercised through tap-auth's resolver once it lands. |

---

### Outside Conformance
----
RID: `req-mcp-conformance`

Status: `Proposed`

The MCP project's own tools check the route from outside, in CI (owner ruling Q13):

- the official conformance suite: `npx @modelcontextprotocol/conformance server --url <url>`, run with
  `--spec-version 2025-11-25` and again with `2026-07-28`;
- the MCP Inspector CLI: `npx --yes @modelcontextprotocol/inspector@<pinned> --cli --transport http
  --server-url <url> --header 'Authorization: Bearer <token>' --method tools/list` (and `tools/call`), with
  `--protocol-era legacy` and `modern`.

Node runs only in this CI job, never in a product image. Not confirmed (2026-12-06): a bearer-token option
for the conformance suite's `server` mode. Without one, the suite checks the unauthenticated surface (the
`401` and its discovery challenge), and the Inspector covers the authenticated calls.

#### Implementation

`.github/workflows/conformance.yml` boots the in-package `ci` record with the plugin editable, switches the
route on, mints a short-lived token, and runs both tools. Until tap-auth's OAuth lands, the token comes from
a test-only stub of the resolver contract.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-conformance-1 | Suite Passes, Both Revisions | Proposed | The conformance suite's required set passes for 2025-11-25 and for 2026-07-28, on every PR. | |
| req-mcp-conformance-2 | Inspector Lists And Calls | Proposed | The Inspector CLI, with a token, lists `grid.schema.describe` and calls it successfully in both protocol eras. | |

---

### A Real Client
----
RID: `req-mcp-real-client`

Status: `Proposed`

This is the end-to-end proof (`req-tap-ai-mcp-3`; X1 of the authoring session). Claude Code, registered with
`claude mcp add --transport http --client-id <pre-registered id> --callback-port <port> tap
<origin>/api/mcp/`, completes `tap_auth`'s OAuth flow against the one pre-registered client (D11). It then
calls `grid.schema.describe` through `/api/mcp/` as its human, and the call appears in `tap_ai.tool_call`. It
waits on tap-auth's OAuth build.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-real-client-1 | Claude Code Answers A Question | Proposed | On a dev stack, Claude Code answers "what entity types does this grid hold?" through `grid.schema.describe` over `/api/mcp/`, and the matching `tap_ai.tool_call` record names the human and the Claude Code client. | Recorded run, not a CI test. |

---

### Backlog

- `req-mcp-streaming`: server-sent events, resumable streams and `Mcp-Session-Id` sessions. Out by D2.
- `req-mcp-resources-prompts`: MCP resources and prompts. Not asked for.
- `req-mcp-write-tools`: tools that write. Phase 1 is read-only (`req-ai-readonly-v0`).
- `req-mcp-endpoint-tokens`: opt-in tokens restricted to particular endpoints (owner ruling Q8c).
