# Phase 7 — Execution Contracts

These are planning defaults derived from the repository specification. Record any reconciliations in the owning plan summary before other plans rely on them.

## Routes and data contracts

| Surface | Owner | Contract |
|---|---|---|
| `/api/v1/agents` and children | 07-04, 07-05, 07-11, 07-12, 07-13 | Quart routes use the documented API prefix and generated policy. Manage agent, session, template, prompt, tag, version and debug records through scope-checked services. Completions use `agent_id`, `message`, `stream` and authorized session identity. |
| `/api/v1/mcp/servers`, `/api/v1/plugin/tools` | 07-15 | Python outbound-client catalogue. Resolve the docs' relative paths under the API prefix. Responses contain safe metadata only. Existing Go `/api/v1/mcp` ownership stays intact. |
| `/agent/share` | 07-22 | Public SPA route with a separate scoped release capability for its data and run API. Use a revocable opaque token stored as a digest, remove it from retained URLs and traces where possible, and authorize each input and tool grant. |
| `/v1/agent/<agent_id>/webhook` | 07-23 | Public ingress policy reaches a handler with per-release signature verification, a bounded raw body, freshness, recorded delivery identity and authorized dispatch. Credential management is authenticated. |

- The server owns active workspace, principal and model/dataset/tool grants. Agents retain owner and workspace scope. A team read grant never grants execution over otherwise unshared datasets or tools. Legacy no-workspace rows require deterministic ownership or remain unavailable pending remediation.
- Save with revision comparison. Write an immutable version and capture its ID before launching a run. Dataflow debug and webhook use the same snapshot reader. Session queries qualify both `source=agent` and the parent identity.
- Prefer MySQL as checkpoint and dispatch authority with Valkey/Redis for lease or acceleration. Review lease expiry, fenced commits, queue crash boundaries and the outbox/worker against current primitives. Record run, attempt, version, phase cursor, invocation ID and checkpoint revision. Node and upstream side effects with uncertain delivery require idempotency support or an explicit ambiguous failure.
- SSE uses `{type, data, message_id, created_at, session_id}`. Add run and invocation IDs inside payloads, consistent timestamp units and monotonically increasing sequence numbers for replay. Emit node start/finish with component identity, authorized redacted inputs/outputs, elapsed time and product-visible progress text. A terminal outcome occurs once. Restore saved state before replay and support waiting, resumed and cancelled outcomes.

## Runtime and cost

- Keep graph logic independent of Quart. Separate DSL and run values, register only known component factories, and treat each nested loop body as a bounded DAG. Keep source IDs through context assembly, answer streaming and persisted citations.
- Dispatch only reviewed tools under per-run identity, schema, endpoint allowlists and deadlines. Prevent unapproved destination changes on redirect and browser subrequests. Scope SQL to read-only credentials and an allowlisted data source. Keep outputs and generated artifacts within declared byte, row and workspace limits.
- Default sandbox settings come from the project docs. Configure pool size, maximum memory, execution timeout and internal RPC via Compose/environment. Manager authenticates callers and controls a dedicated runtime interface, exact approved runner images and single-use leases. Runners lack network, mounts for service data, secrets, runtime control, extra privileges and arbitrary user-controlled runtime options.
- Live evidence records provider, exact model/tool, maximum call count including retries and repair, token/work limits and spend ceiling. Refuse execution when a live selection lacks a matching approved scope or exceeds remaining allowance. Offline and self-hosted verification can proceed within existing local authority.
