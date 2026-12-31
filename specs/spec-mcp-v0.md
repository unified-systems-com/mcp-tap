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

**A caller-wide gate, then three states, never two.** A caller without `ai.delegate` is refused before any
tool name is looked up. Every `tools/call` gets the same `capability_denied` naming only `ai.delegate`, whatever the
name (configured, unconfigured or unregistered), and `tools/list` is empty. So that refusal reveals nothing about
which tools exist. For a caller with `ai.delegate`, every tool is one of three things:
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
| 4 | Conformant, Checked From Outside | In CI, for both revisions, the MCP project's conformance suite passes its required set against the authenticated route, and its Inspector lists and calls a tool. |
| 5 | Nothing Held Open | One HTTP response per POST: no stream, no session, no state between requests. |

## Requirements

| RID | Name | Status | Notes |
| --- | --- | :---: | --- |
| req-mcp-route | [The Route](#the-route) | Proposed | `POST /api/mcp/`, the mount root, accepting an OAuth bearer token or core's `idp_jwt` credential (f, m, contract 2; `idp_jwt` added 2026-12-15, unified-systems-com/tap#1990) |
| req-mcp-configuration | [Operator Settings](#operator-settings) | Proposed | `tools` and `allowed_origins` on the `mcp` RunConfiguration, required, read live (Q16, origins ruling, tap-api Q7) |
| req-mcp-transport-checks | [Origin And Header Checks](#origin-and-header-checks) | Proposed | Present-unlisted `Origin` → `403`; header/body mismatch → `400` |
| req-mcp-protocol | [Two Revisions, One Reply](#two-revisions-one-reply) | Proposed | 2026-07-28 and 2025-11-25 through `mcp-types`; no stream, no session (Q6, Q6c, D2) |
| req-mcp-tools | [Tools From The Registry](#tools-from-the-registry) | Proposed | List and call through `tap_ai.registry` as the human, under the token's ceiling; step-up `403` |
| req-mcp-audit | [Recorded By Core](#recorded-by-core) | Proposed | `tap_ai.tool_call` (adapter `"mcp"`) and `tap_auth.auth_failed`; nothing plugin-side |
| req-mcp-body-limit | [Site-Wide Body Limit](#site-wide-body-limit) | Proposed | No MCP-specific limit; the instance's 2,621,440 bytes, tested (Q14) |
| req-mcp-security | [Security Posture](#security-posture) | Proposed | No passthrough; the instance audience (Q8); scope-minimal challenges |
| req-mcp-conformance | [Outside Conformance](#outside-conformance) | Proposed | Official conformance suite and Inspector CLI in CI, both revisions (Q13) |
| req-mcp-real-client | [A Real Client](#a-real-client) | Proposed | Claude Code end to end, after tap-auth's OAuth lands (X1, `req-tap-ai-mcp-3`) |
| req-mcp-streaming | [Streaming And Sessions](#backlog) | Backlog | SSE, resumable streams, `Mcp-Session-Id` (D2) |
| req-mcp-resources-prompts | [Resources And Prompts](#backlog) | Backlog | Not asked for |
| req-mcp-write-tools | [Write Tools](#write-tools) | Proposed | A listed `write`-class tool is served as a read tool is; class shown as MCP annotations; input-dependent scopes step up |
| req-mcp-browser-clients | [Browser Clients](#backlog) | Backlog | CORS for browser-based clients; v0 serves none |
| req-mcp-endpoint-tokens | [Endpoint-Restricted Tokens](#backlog) | Backlog | Opt-in per-endpoint audience (owner ruling Q8c) |

---

### The Route
----
RID: `req-mcp-route`

Status: `Proposed`

The plugin is a Django app whose `get_api_router()` returns one Ninja router, which `tap_api` mounts at
`/api/mcp/` (the app label, verbatim; ruling f). That router has exactly one operation: `POST` at the mount
root (ruling m). Its auth is `tap_auth.ninja_auth.Accepts("oauth_bearer", "idp_jwt")`, so a session cookie never
reaches it and no CSRF check applies (contract 2, §4). By the time the operation runs, `tap_auth`'s
credential middleware has resolved the token: `request.user` is the token's human, and
`request.tap_credential` carries the client, scopes and credential handle (contract 2, §3). A request with no
token never reaches the operation. It is answered `401` with
`WWW-Authenticate: Bearer resource_metadata="<origin>/.well-known/oauth-protected-resource/api/mcp/"`, the
discovery path MCP clients follow (contract 2, A1).

**What the route needs from core before it serves.** Three things outside this plugin, each refused until it
is in place: the four agent tool bounds in the boot profile's `ai.bounds` (`req-tap-ai-bounds`,
`req-boot-ai-section`), without which `api_route on mcp` refuses (`req-mcp-tools-4`); a source of credentials,
one or both of: TAP's agent authorization server, switched on by the boot profile's `auth.agent_oauth` section
with an `oidc_signing_key` install secret declared in its `secrets` list (`req-tap-auth-oauth-server`,
`tap_auth/specs/spec-tap-auth-agent-oauth-v0.md`), without which `register_oauth_client` refuses and no client can
hold a TAP-issued bearer token; or an upstream issuer declared in `auth.idp_jwt` with its users linked
(`req-tap-auth-idp-jwt`, core 0.8.0; Teleport MCP access is the first), whose signed JWTs the route accepts as the
`idp_jwt` kind; and the `mcp` Receiver node, which `manage.py boot` reconciles and a plain restart does not,
before the route's configuration can be saved (`req-mcp-configuration`). The README's "Switching the route on"
gives the operator's order.

#### Implementation

- `tap_plugin/mcp/api.py`: `router = Router(auth=Accepts("oauth_bearer", "idp_jwt"))`, plus one `@router.post("")`
  that takes `request: HttpRequest` and reads `request.body` itself. There is no Ninja body schema, because
  JSON-RPC sends every method to one URL (Phase C, approved Q14).
- `tap_plugin/mcp/apps.py`: `McpConfig.get_api_router()` returns `router`. `McpConfig.api_route_preflight()`
  reports a missing or incomplete configuration (`req-mcp-configuration`).
- Any other HTTP method on `/api/mcp/`, `OPTIONS` included, is answered `405` by Ninja, because only `POST` is
  routed. v0 serves no browser: the route sends no CORS headers, so a browser's CORS preflight gets `405` and no
  cross-origin call proceeds (`req-mcp-browser-clients` is backlog).
- While the operator switch is off (`manage.py api_route off mcp`, `tap_api`'s), the mount answers `404`,
  `tap_api`'s off answer.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-route-1 | Token Credentials Only | Proposed | With the mount on, a `POST /api/mcp/` carrying only a valid session cookie is answered `401` with the `resource_metadata` challenge above, and no handler code runs. | Contract 2, §4 step 5 and A1. |
| req-mcp-route-2 | Runs As The Token's Human | Proposed | A `POST /api/mcp/` with a valid TAP-issued bearer token, or a valid signed JWT from an issuer declared in `auth.idp_jwt`, reaches the operation with `request.user` equal to the credential's human and `request.tap_credential.kind` equal to `"oauth_bearer"` or `"idp_jwt"` respectively. | The tests set both, per the resolver contract; `idp_jwt` added 2026-12-15 (unified-systems-com/tap#1990). |
| req-mcp-route-3 | POST Only | Proposed | `GET`, `PUT`, `DELETE` and `OPTIONS` on `/api/mcp/` are answered `405`, and no handler code runs; no response from the route, of any method, carries an `Access-Control-*` header. | No browser clients in v0. Review, PR #3. |
| req-mcp-route-4 | Off Means Not Found | Proposed | With the switch off, every request to `/api/mcp/` is answered `404`, whatever credential it carries. | `tap_api`'s, cited. |

---

### Operator Settings
----
RID: `req-mcp-configuration`

Status: `Proposed`

The route's operator settings are one RunConfiguration that CONFIGURES the `mcp` Receiver node (owner ruling
via tap-api, Q7; `req-tap-api-route-switch-5`). After l1, that node is only the configuration anchor `tap_api` keeps
for every mounted route. It is not a receiver execution path: the route is mounted, authenticated and dispatched
as an ordinary `tap_api` route (`req-mcp-route`). The schema is declared by this plugin, and both fields are
required with no default:

- `tools`: the registered `tap_ai` tool names this install exposes over MCP (owner rulings Q27, Q16 "keep").
  An unknown name is refused when the configuration is written. `tools/list` shows the intersection of this
  list and what the registry allows the caller (`req-mcp-tools`).
- `allowed_origins`: the browser origins allowed to call the route (owner ruling, "origins ok"). An empty
  list is valid and allows no browser origin. It is a defence against DNS rebinding and browser
  cross-origin calls only; it does not approve agents, which is `tap_auth`'s client registry (D11, Q35a).

The settings are read live on every request: an edit takes effect on the next request, with no staging and no
reload (owner ruling 2026-12-06, accepting l1's drops for `/mcp`). The check is made per request, not only when the route is
switched on. If the configuration is missing, or fails its schema, while the switch is on, the request is answered
exactly as the switch-off answer (`404`) before any dispatch, and no tool runs. A missing configuration never
falls back to an empty or default list.

#### Implementation

- `tap_plugin/mcp/configuration.py`: `CONFIG_SCHEMA`, a JSON Schema in which both fields are required.
  `tools` is an array of strings. A validator rejects any name `tap_ai.registry` does not hold. A tool's class
  is not checked: a `write` tool is served when the list names it (`req-mcp-write-tools`).
- Registration is checked again on every request: before the configured list is passed to the registry as
  `listed=`, any name no longer registered is dropped. So a saved configuration never names a tool a later
  release removed.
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
| req-mcp-configuration-5 | Read Tools Only | Retired | Was: writing a configuration whose `tools` names a registered tool whose class is not `read` is refused. Retired by `req-mcp-write-tools`: a listed write tool is served. | `req-ai-readonly-v0`. Review finding, PR #3. |
| req-mcp-configuration-4 | Fails Closed While On | Proposed | With the route switched on and serving, deleting the configuration, or saving one that fails the schema by another path, makes the next request answer `404` before dispatch; no tool runs. | Review finding, PR #3. |
| req-mcp-configuration-6 | Still Registered Per Request | Proposed | With a saved configuration naming a registered tool, removing that tool from the registry, with the configuration unchanged, makes the next `tools/list` omit it and the next `tools/call` of it answer as an unknown tool; it does not run. A tool's class is not part of this check since `req-mcp-write-tools`. | Review, PR #3. |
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
- Under 2026-07-28, the `MCP-Protocol-Version`, `Mcp-Method` and (for `tools/call`) `Mcp-Name` headers are
  required on every message, notifications included. A missing, malformed or disagreeing header is answered `400` with a JSON-RPC error
  `-32020` (`HeaderMismatch`), as the 2026-07-28 Streamable HTTP transport requires. Under 2025-11-25, only
  `MCP-Protocol-Version` applies, after `initialize`. The full status matrix is in `req-mcp-protocol`.

#### Implementation

`tap_plugin/mcp/transport.py`: `check_origin(request, allowed)` runs before the body is parsed. `check_headers(request,
message)` runs after parsing and before dispatch. The `400` body is a JSON-RPC error carrying `mcp_types.jsonrpc.HEADER_MISMATCH`.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-transport-checks-1 | Unlisted Origin Refused | Proposed | With `allowed_origins: []`, a valid-token request carrying `Origin: https://evil.example` is answered `403` and no tool runs; the same request with no `Origin` is served. | |
| req-mcp-transport-checks-2 | Listed Origin Served | Proposed | With `allowed_origins: ["https://app.example"]`, a valid-token request from that origin is served. | |
| req-mcp-transport-checks-3 | Headers Agree With The Body | Proposed | A request whose `Mcp-Method` header says `tools/list` but whose body is `tools/call` is answered `400` with a JSON-RPC error body whose code is `HEADER_MISMATCH`, and no tool runs; agreeing headers are served. | |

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
plugin (owner ruling Q6). Each POST gets exactly one HTTP response, never a stream (D2). The table below is
the whole response contract. It follows the 2026-07-28 Streamable HTTP transport and the 2025-11-25 transport
(both read 2026-12-06). A row not in it does not happen.

**The checks run in this order, and the first that fails answers.** The route switch (`404`); the HTTP method
(`405`, Ninja's, before authentication); the credential (`401`, `tap_auth`'s); the configuration (`404`, so
with the route on an unauthenticated request learns nothing about it); the bound ceiling (`500`,
`req-mcp-tools-7`); `Origin` (`403`); the body size (`413`, when the body is read); parsing (`400`); revision
selection; the 2026-07-28 headers; then dispatch, where the `ai.delegate` gate comes before the tool name is
looked up.

| Revision | Request condition | HTTP status | Body |
| --- | --- | :---: | --- |
| either | No or refused credential | `401` | none; `WWW-Authenticate` per contract 2 (`tap_auth`'s) |
| either | Route off, or configuration missing or invalid | `404` | none (`tap_api`'s off answer) |
| either | Not `POST` | `405` | none |
| either | Bound context carries no ceiling (a wiring fault) | `500` | none (`req-mcp-tools-7`) |
| either | Body over the site-wide limit | `413` | none (`req-mcp-body-limit`) |
| either | `Origin` present and not in `allowed_origins` | `403` | none |
| either | Body is not one JSON-RPC message (unparseable, or a batch) | `400` | JSON-RPC error `-32700` or `-32600`, `id` null |
| 2026-07-28 | `MCP-Protocol-Version`, `Mcp-Method` or required `Mcp-Name` missing, malformed or disagreeing with the body, including a `_meta` of 2026-07-28 under any other header value | `400` | JSON-RPC error `-32020` (`HeaderMismatch`) |
| 2026-07-28 | A notification, its headers agreeing | `202` | none; ignored, since this revision serves no notification |
| 2026-07-28 | Method not in this revision's served set | `404` | JSON-RPC error `-32601` (`METHOD_NOT_FOUND`) |
| 2025-11-25 | Method not in this revision's served set | `200` | JSON-RPC error `-32601` |
| either | A message whose `_meta` names a revision other than 2026-07-28; or, with no `_meta`, a non-`initialize` message whose header names a revision other than 2025-11-25 (a header of 2026-07-28 with no `_meta` is the `-32020` row) | `400` | JSON-RPC `UnsupportedProtocolVersion` error listing `2025-11-25` and `2026-07-28` |
| 2025-11-25 | A request after `initialize` with no `MCP-Protocol-Version` header | `400` | JSON-RPC `UnsupportedProtocolVersion` error (absent means 2025-03-26, which is not served) |
| 2025-11-25 | `initialize`, with or without the header | `200` | result negotiated per `req-mcp-protocol-5` |
| 2025-11-25 | `notifications/initialized` | `202` | none |
| either | Params fail `mcp-types` validation, or, for a caller holding `ai.delegate`, an unknown tool name | `200` | JSON-RPC error `-32602` (`INVALID_PARAMS`), with the `known` list for an unknown tool |
| either | `tools/call` by a caller without `ai.delegate`, whatever the name | `200` | JSON-RPC error naming only `ai.delegate`, with no `known` list; this row wins over the unknown-tool and step-up rows (`req-mcp-tools-5`) |
| either | `tools/list` by a caller without `ai.delegate` | `200` | an empty `tools` result (`req-mcp-tools-5`) |
| either | Listed tool, human holds it, token scopes do not cover it | `403` | JSON-RPC error; `WWW-Authenticate: Bearer error="insufficient_scope", scope="..."` |
| either | Tool ran and failed (input rejected by the tool, a bound exceeded, a service error) | `200` | `tools/call` result with `isError: true` and a text explanation |
| either | A result that fails its revision's server schema (a server bug) | `200` | JSON-RPC error `-32603` (`INTERNAL_ERROR`), no tool output (`req-mcp-protocol-6`) |
| either | Any other server fault once the message is parsed (a tool handler raising an exception the registry does not type, say) | `200` | JSON-RPC error `-32603`, the request's own `id`, message `Internal error` and nothing else (`req-mcp-protocol-8`) |
| either | A server fault inside `protocol.handle` before the message is parsed | `200` | JSON-RPC error `-32603`, `id` null (`req-mcp-protocol-8`) |
| either | A server fault while handling a parsed notification | `202` | none: a notification gets no JSON-RPC answer (`req-mcp-protocol-8`) |
| either | Success | `200` | the method's result, built and checked as `req-mcp-tools` says |

Where the transport text is silent, the row is this spec's choice, stated rather than left to the implementer.
That covers the 2025-11-25 unknown-method row and the header rules for a 2026-07-28 notification: the 2026-07-28
page leaves notification headers undefined, and the route requires them anyway, so the header and body agreement
check has no exception.

**A server fault is answered as the request it belongs to.** Every `-32603` reply travels with HTTP `200`, the
way the schema-failure row already did. It carries the request's `id` whenever the message was parsed, and a
null `id` only when the fault came before the `id` could be read, the one case JSON-RPC 2.0 allows a null `id`
for. A notification that faults gets `202` and no body, as every notification does. These rows cover faults
inside `protocol.handle`; a fault in reading the body or rendering the reply is outside them and left to
Django's handling. The reply names no exception, path or traceback. (Changed 2026-12-11: a fault that escaped dispatch was
answered `500` with a null `id`, although the `id` was known.)

There is no server-sent event stream and no `Mcp-Session-Id`, on either revision.

#### Implementation

- `tap_plugin/mcp/protocol.py`:
  - parse the body as one JSON-RPC message with `mcp_types.jsonrpc`. Unparseable JSON gets `PARSE_ERROR`. A batch
    (a JSON array) or anything that is not one JSON-RPC message gets one `INVALID_REQUEST` for the whole body;
  - determine the revision, first match wins:
    1. a message carrying `_meta["io.modelcontextprotocol/protocolVersion"]` is that revision. 2026-07-28 is
       served, and its headers are then checked against it; any other value is `UnsupportedProtocolVersion`;
    2. otherwise `initialize` takes its revision from `params.protocolVersion`, since the handshake comes before
       any negotiated header. A client offering 2025-11-25 is answered 2025-11-25; any other offer gets the
       server's one handshake revision, 2025-11-25, per the handshake's negotiation rule;
    3. otherwise the `MCP-Protocol-Version` header decides: 2025-11-25 is served; 2026-07-28 without `_meta` is
       `HeaderMismatch` (the header and body disagree); absent (meaning 2025-03-26) or any other value is
       `UnsupportedProtocolVersion`;
  - validate with `mcp_types.methods.validate_client_request` / `validate_client_notification` for that
    revision.
- Fixed server facts answer `server/discover`, `initialize` and `ping`. `notifications/initialized` is
  answered `202` with no body.
- Errors and statuses follow the matrix above. `initialize` never gets `UnsupportedProtocolVersion`: an older
  offer is negotiated to 2025-11-25, and the client decides whether to continue.
- Every outgoing result is built with `mcp_types.methods.serialize_server_result(method, revision, data)`, which
  validates it against that revision's server surface, so a reply that would not parse in that revision is never
  sent. A failure there is a server bug, answered JSON-RPC `-32603` (`INTERNAL_ERROR`), with no tool output in it.
- `protocol.handle` answers every fault after parsing itself, through `_fault`, with the parsed `id`. The route's
  own catch in `api.py` is left only for a fault before parsing, and answers it with a null `id`.
- Dependency: `mcp-types` pinned to an exact version in `pyproject.toml`. Its only requirements, `pydantic`
  and `typing-extensions`, are already in TAP's lock.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-protocol-1 | Modern Revision | Proposed | A 2026-07-28 `server/discover` gets one JSON reply naming the server and its tools capability; `tools/list` and `tools/call` work with no prior handshake. | |
| req-mcp-protocol-2 | Handshake Revision | Proposed | A 2025-11-25 `initialize` gets a reply naming 2025-11-25; `notifications/initialized` gets `202` with no body; `ping` gets an empty result; `tools/list` and `tools/call` follow. | |
| req-mcp-protocol-5 | Headerless Initialize | Proposed | An `initialize` with no `MCP-Protocol-Version` header and `params.protocolVersion: "2025-11-25"` is answered with `protocolVersion: "2025-11-25"`; one offering an older revision is answered 2025-11-25 too, and the client decides. | Review finding, PR #3. |
| req-mcp-protocol-3 | The Matrix Holds | Proposed | One test per row of the response matrix, for each revision the row names, asserting the HTTP status and the body shape (none, the JSON-RPC error code, or the result). That includes missing modern headers (`400`/`-32020`), an unknown modern method (`404`/`-32601`), an unknown legacy method (`200`/`-32601`), a revision outside the two (`400` `UnsupportedProtocolVersion`), and a batch (`400`/`-32600`). | Matrix added after review, PR #3. |
| req-mcp-protocol-6 | Outgoing Validated | Proposed | Every result body the route sends, in both revisions, passes `mcp_types.methods.validate_server_result` for its method and revision; a forced invalid result is answered `-32603` and carries no tool output. | Review, PR #3. |
| req-mcp-protocol-7 | Revision Precedence | Proposed | A `tools/list` with `_meta` 2026-07-28 and header `2025-11-25` is answered `400`/`-32020`; one with `_meta` naming `2099-01-01` and header `2026-07-28` is answered `400` `UnsupportedProtocolVersion`; one with no `_meta` and header `2026-07-28` is answered `400`/`-32020`; one with no `_meta` and header `2025-11-25` is served. | Review, PR #3. |
| req-mcp-protocol-8 | Server Fault Keeps The Id | Proposed | A `tools/call` of a listed tool whose handler raises an untyped exception is answered `200` with JSON-RPC `-32603`, the request's `id` (a number or a string), `message: "Internal error"` and no other detail, in both revisions; a fault before the body is parsed is answered `200`/`-32603` with `id` null; a parsed notification that faults is answered `202` with no body. | Issue log against v0.1.1, MCP-2 (2026-12-11). |
| req-mcp-protocol-4 | No Stream, No Session | Proposed | No response carries `Content-Type: text/event-stream` or an `Mcp-Session-Id` header, on either revision. | D2. |

---

### Tools From The Registry
----
RID: `req-mcp-tools`

Status: `Proposed`

`tools/list` and `tools/call` go only through `tap_ai.registry`, as `request.user`, under the request's bound
caller context, whose `scope_ceiling` is the one place the token's scopes reach the registry (owner rulings Q72a
and j; `req-tap-ai-mcp-1`, `-7`, `-9`; tap#1766 SC1). The registry checks,
once at the top of each call, that the human holds `ai.delegate` and the tool's whole declared capability set,
and that the token's scopes cover it. This plugin adds the install's `tools` list as the outer bound. The set
`tools/list` shows, the set `tools/call` runs, and the `known` list of an unknown-tool error are the same
set. A listed tool the human holds but the token does not cover is the one named exception: it is answered
`403` with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<missing>"`, the RFC 6750 step-up the
MCP authorization specification adopts. The first tool is `grid.schema.describe` (owner ruling Q4).

**From registry to MCP.** The registry's tool records and outputs are not MCP messages. The route maps them, per
the MCP tools contract (2026-07-28 and 2025-11-25):
- A tool's `name` and `description` map directly. Its `input_schema` becomes `inputSchema`, a JSON Schema object,
  never null. Its `output_schema` becomes `outputSchema`.
- A successful call becomes `structuredContent` holding the registry's output, which conforms to `outputSchema`.
  It also carries one `text` content block with the same output serialised as JSON, as the tools contract
  recommends, so a client that reads only `content` still sees it. Under 2026-07-28 the result also carries
  `resultType: "complete"`.
- A call that ran and failed becomes a result with `isError: true` and a `text` block explaining the failure, so
  the model can correct it. This covers input the tool rejects, a bound exceeded, and a service error. Only
  protocol faults, an unknown tool, and invalid params are JSON-RPC errors (the matrix in `req-mcp-protocol`).

#### Implementation

- `tap_plugin/mcp/tools.py`: `list_tools(request, configured)` and `call_tool(request, configured, name,
  arguments)` call `tap_ai.registry` with `adapter="mcp"`, `caller` the request's caller context,
  `client=request.tap_credential.client_id`. The token's scopes are not passed: the registry reads them from
  `require_caller_context().scope_ceiling`, which `tap_auth` sets for a bearer request. `None` means no ceiling, and
  an empty set means the token grants nothing (tap#1766 SC1–SC6; owner ruling, tap-auth Q8a).
- No ceiling is a fault on this route, never "unlimited". Every request here is an `oauth_bearer` or `idp_jwt` request, and core binds a ceiling for both, so
  its bound context must carry a ceiling. If `scope_ceiling` is `None`, the route answers `500` with no detail
  before dispatch and no tool runs. A wiring fault fails closed.
- No response-size bound of its own (owner ruling Q17, 2026-12-06). `TAP_AI_BOUNDS` is the output bound: the
  registry refuses an over-bound output before the route sees it. MCP carries the output twice
  (`structuredContent` and a text copy), so the reply is at most about twice the byte bound. Django, gunicorn and
  nginx bound requests, not responses.
- The registry's `TAP_AI_BOUNDS` must be set before the route serves (`req-tap-ai-bounds`).
  `api_route_preflight()` reports them unset. Their values are brought to the owner before the
  real-client proof.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-tools-1 | Listing Is The Intersection | Proposed | `tools/list` shows exactly the configured tools whose whole declared capability set the human holds and the token's scopes cover; nothing for a human without `ai.delegate`. A capability only some inputs need (`may_require`) is not part of that set and hides nothing (`req-mcp-write-tools-5`). | `req-tap-ai-mcp-7`. |
| req-mcp-tools-2 | Step-Up Named | Proposed | With a human holding `grid.discover` and a token without it, `tools/call` of `grid.schema.describe` is answered `403` with `insufficient_scope` and `scope="grid.discover"`, and the tool does not run. | `req-tap-ai-mcp-9`. |
| req-mcp-tools-5 | Delegate Gate Before Any Name | Proposed | For a human without `ai.delegate`, `tools/call` of `grid.schema.describe` (configured and held), of a registered but unconfigured tool, and of an unregistered name each get the identical `capability_denied` naming only `ai.delegate`, with no scope challenge and no `known` list; `tools/list` is empty. | Review finding, PR #3; `req-tap-ai-mcp-9`. |
| req-mcp-tools-6 | Results Are MCP Results | Proposed | For `grid.schema.describe` in both revisions: `tools/list` shows `inputSchema` and `outputSchema` from the registry; a successful `tools/call` returns `structuredContent` equal to the registry output plus a `text` block of the same JSON, and `resultType: "complete"` under 2026-07-28; a call with input the tool rejects returns `isError: true` with a `text` explanation, not a JSON-RPC error. One example of each is in `tap_plugin/mcp/tests/examples/`. | Review, PR #3. |
| req-mcp-tools-3 | Unknown Is Unknown | Proposed | For a human holding `ai.delegate`: a tool not in `tools`, a tool the human lacks, and an unregistered name each get the same unknown-tool error, with the same `known` list. A human without `ai.delegate` gets `req-mcp-tools-5` instead. | One disclosure set. Scoped to `ai.delegate` holders after review, PR #3. |
| req-mcp-tools-7 | Ceiling Required | Proposed | An `oauth_bearer` or `idp_jwt` request reaching the operation with a bound context whose `scope_ceiling` is `None` is answered `500` with no detail, and no tool runs; with an empty ceiling, `tools/list` is empty. | Review, PR #3: no ceiling never means unlimited here. |
| req-mcp-tools-4 | Bounds Required | Proposed | With `TAP_AI_BOUNDS` unset, `api_route on mcp` refuses, naming it. | `req-tap-ai-bounds`. |

---

### Recorded By Core
----
RID: `req-mcp-audit`

Status: `Proposed`

Each `tools/call` is recorded by `tap_ai`'s existing one-record-per-call `tap_ai.tool_call` log, written
because the route calls the registry as adapter `"mcp"`. That includes every call refused on tool identity, capability or scope: a name outside the install's `tools`, a
tool the human lacks, and a step-up. The route never makes those decisions itself. Transport refusals made before
dispatch (credential, origin, header, configuration, body size) are not tool calls. They are recorded by
`tap_auth.auth_failed` where they concern a credential, and otherwise only by the web server's access log.
It passes the install's `tools` to the registry, which refuses and records it, naming an unknown tool
`<unknown>`. This needs `tap_ai.registry.call` to take the install's list as `listed=`, and to read
`CallerContext.scope_ceiling`. Both are core changes (`req-tap-ai-mcp-5`; tap#1766 SC4) that this plugin's authoring
session builds in core, cited here as dependencies. A refused credential is recorded by `tap_auth`'s
`tap_auth.auth_failed` log. The plugin writes no record and no log line at INFO or above of its own (owner ruling 2026-12-06, via
mcp-build-support). At no level does it log a token, a header value or a request body.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-audit-1 | One Call, One Record | Proposed | One `tools/call` produces exactly one `tap_ai.tool_call` record, naming adapter `mcp`, the tool (or `<unknown>`), the human, the client and the outcome, whether it ran, was refused as unknown, refused for capability, or refused for scope; a `tools/list` produces none. | Refusals included: review finding, PR #3 (Codex 4). |
| req-mcp-audit-2 | No Plugin Records | Proposed | No logger under `tap_plugin.mcp` writes at INFO or above during a served request, and with DEBUG enabled no record under it contains the bearer token, a header value or the request body. | |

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
| req-mcp-body-limit-1 | Over The Limit Refused | Proposed | A valid-token `POST /api/mcp/` whose body exceeds the limit is refused `413` with no body, and no tool runs. That holds through nginx (`client_max_body_size`) and also when the request reaches Django directly, with `DEBUG` on and off: the route reads `request.body` inside its own `try`, and answers Django's `RequestDataTooBig` with `413` itself. Left to Ninja's default handler, that error is a `500` carrying a plain-text traceback when `DEBUG` is on (django-ninja 1.6.2, `ninja/errors.py`). | Review, PR #3. |

---

### Security Posture
----
RID: `req-mcp-security`

Status: `Proposed`

This follows the MCP security best practices (2026-07-28 revision) as they apply to a stateless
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

- the official conformance suite, `@modelcontextprotocol/conformance server --url <url> --requirements <revision>`,
  run with `2025-11-25` and again with `2026-07-28`. `--requirements` runs exactly the frozen set a revision
  requires, which is the right gate; `--spec-version` only filters client scenarios;
- the MCP Inspector CLI, `@modelcontextprotocol/inspector --cli --transport http --server-url <url> --method
  tools/list` (and `tools/call`), with `--protocol-era legacy` and `modern`.

**Both are pinned to a reviewed lockfile.** The job installs them with `npm ci` from a committed `package.json`
and `package-lock.json` holding exact versions and integrity hashes. `npm ci` still downloads them, but only those
exact versions, and fails on any integrity mismatch. The job never resolves a package with `npx` against the
registry. A version moves only by a reviewed lockfile change.

**The test token never appears in argv or in logs.** It is minted for the job only, lives for a few minutes, is
registered with the runner's log mask (`::add-mask::`) before any use, and reaches the Inspector only through a
non-argv input: a header or config file, or an environment variable. If the pinned Inspector version has no such
input, the authenticated step fails the job rather than passing the token on the command line, and the pin moves
only to a version that has one.

Node runs only in this CI job, never in a product image.

**The suite tests authenticated behaviour.** Its server mode has no bearer-header option (checked 2026-12-06), so
the job puts a small test-only forwarding proxy in front of the route. The proxy adds the job's test token to each
request, and the route's own bearer checks stay in force. The suite is pointed at the proxy for the protocol
requirements. A second run straight at the route, with no token, checks the unauthenticated surface: the `401`
and its discovery challenge. The proxy exists only in the CI job, is never shipped, and keeps the token off argv
and out of logs, under the same rules as above. Its boundary:
- it listens on `127.0.0.1` inside the job, on a port chosen at start, and exits with the job;
- it forwards only to the job's own route URL, fixed at start. It follows no redirect, and adds the token to no
  request for any other host or path;
- the token belongs to a test human on the job's disposable CI grid, holding only `tap_agent_reader`, and is
  minted in the job. No repository or organisation secret is involved.

#### Implementation

`.github/workflows/conformance.yml` boots the in-package `ci` record with the plugin editable, switches the
route on, mints a short-lived token, and runs both tools. Until tap-auth's OAuth lands, the token comes from
a test-only stub of the resolver contract.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-conformance-1 | Required Set Passes, Authenticated | Proposed | On every PR, `--requirements 2025-11-25` and `--requirements 2026-07-28` each pass in full, run through the test-only token proxy; a direct run with no token sees the `401` and its `resource_metadata` challenge. This is a completion gate for the implementation. The Inspector and the real-client proof are additional, not substitutes. | Review, PR #3. |
| req-mcp-conformance-3 | Pinned, Token Off Argv | Proposed | Both tools install with `npm ci` from the committed lockfile, with no `npx` resolution; the token appears in no process argument list or job log; the proxy listens on loopback only and forwards to no host but the route. | Review findings, PR #3. |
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

### Write Tools
----
RID: `req-mcp-write-tools`

Status: `Proposed`

A registry tool whose class is `write` is carried like any other once the install lists it (core's
`req-tap-ai-write-tools`, which replaced `req-ai-readonly-v0`'s phase-1 promise for the registry). The route adds
no rule of its own for a write: the registry decides who may call it, under which scopes, and what is recorded,
exactly as it does for a read. Three things are this plugin's:

1. **The install's `tools` list is the switch.** A write tool that is registered, and that the person holds, is
   not served until an operator names it in `tools`. No shipped or example configuration names one. The list is by name and carries no class: a listed name is served whatever class the registry gives it, so an operator reviews the list when upgrading core, in case a release changes what a listed tool does.
2. **The class is shown as a hint.** Each `tools/list` entry carries MCP `annotations`: `readOnlyHint` is true for
   a `read` tool and false for a `write` tool; `destructiveHint` is true for a `write` tool, because the
   registry's class does not say whether a write can remove anything and the cautious hint is the honest one;
   `openWorldHint` is false for both, since no tool reaches outside the install. These are hints for a client's
   own prompts and never a control: a client that ignores them gains nothing, because the registry authorizes
   every call.
3. **A scope only some inputs need is a step-up when it is needed.** A tool may declare a capability only some of
   its inputs need (core's `may_require`; a GRIFT document needs `grid.delete` only when it removes something).
   Such a capability hides nothing in `tools/list`. When an input needs it, the person holds it and the token's
   scopes omit it, the registry answers `insufficient_scope` naming it, and the route answers `403` with the same
   `WWW-Authenticate` challenge as for a missing required scope (`req-mcp-tools`). An OAuth client can
   re-authorize for the named scope. An `idp_jwt` caller cannot: its scopes are fixed by the issuer's entry in the
   boot record, so for that caller the `403` names what an operator would have to add there.

What a write tool may do, what it records and who it acts as are core's (`spec-tap-ai-v0.md`,
`req-tap-ai-write-tools`; for GRIFT submission, `spec-grid-import-grift.md`). A person without the tool's required
capabilities does not see it and is answered as for an unknown tool, as for any tool (`req-mcp-tools-3`).

#### Implementation

- `tap_plugin/mcp/tools.py`: `listable()` keeps each configured name still registered, whatever its class;
  `tool_annotations(tool)` maps the registry class to the three hints; `call_tool` is unchanged, since it already
  turns the registry's `insufficient_scope` into the `403` challenge.
- `tap_plugin/mcp/configuration.py`: `registry_errors()` names only a tool the registry does not hold.
- The manifest's `requires_tap` floor is the first core release that registers a write tool and raises
  `insufficient_scope` for a `may_require` capability.

#### Acceptance Criteria

| ACID | Title | Status | Description | Notes |
| --- | --- | :---: | --- | --- |
| req-mcp-write-tools-1 | A Listed Write Tool Is Served | Proposed | With a `write`-class tool named in `tools`, the configuration is valid; a person holding its required capabilities, with a token covering them, sees it in `tools/list` and `tools/call` runs it, in both revisions. A person who lacks a required capability does not see it and is answered as for an unknown tool. | |
| req-mcp-write-tools-2 | The List Is The Switch | Proposed | A registered `write`-class tool not named in `tools` is absent from `tools/list` and `tools/call` of it answers as an unknown tool, for a person who holds every capability; it does not run. | |
| req-mcp-write-tools-3 | The Class Is A Hint | Proposed | In both revisions each `tools/list` entry carries `annotations`: `readOnlyHint: true`, `destructiveHint: false` for a `read` tool; `readOnlyHint: false`, `destructiveHint: true` for a `write` tool; `openWorldHint: false` for both. | |
| req-mcp-write-tools-4 | A Missing Required Scope Steps Up | Proposed | For a person holding `grid.write` whose token omits it, `tools/call` of a write tool requiring it is answered `403` with `insufficient_scope` and `scope="grid.write"`, in both revisions; the tool does not run. | Core `req-tap-auth-oauth-scopes-2`. |
| req-mcp-write-tools-5 | An Input-Dependent Scope Steps Up | Proposed | For a write tool declaring `grid.delete` as needed by some inputs, and a token covering its required set and not `grid.delete`: the tool is listed; an input that does not need it runs; an input that needs it is answered `403` with `insufficient_scope` and `scope="grid.delete"`, in both revisions, and the tool does not run; with the scope, the same input runs. | Core `req-tap-ai-tool-may-require-3`, `req-tap-auth-oauth-scopes-5`. |

---

### Backlog

- `req-mcp-streaming`: server-sent events, resumable streams and `Mcp-Session-Id` sessions. Out by D2.
- `req-mcp-resources-prompts`: MCP resources and prompts. Not asked for.
- `req-mcp-endpoint-tokens`: opt-in tokens restricted to particular endpoints (owner ruling Q8c).
- `req-mcp-browser-clients`: browser-based MCP clients, which need CORS on the route. v0 serves none.
