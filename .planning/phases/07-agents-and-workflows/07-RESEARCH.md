---
phase: 07-agents-and-workflows
status: complete
researched: 2026-12-12
---

# Phase 7 — Research

## Repository findings

| Area | Existing implementation | Phase 7 work |
|---|---|---|
| Graph | No `agent/` runtime in the repo | Typed DSL conversion, registry, scheduler and explicit run state. Use the documented Python boundary. |
| Data | `api/db/models/canvas.py` defines UserCanvas, CanvasTemplate, UserCanvasVersion and MCPServer. `api/db/models/chat.py` defines API4Conversation. | Reuse these tables and the migration runner. Bind workspace explicitly when a pre-existing user-only row cannot be resolved safely. Introduce additive tables or columns for durable run state and dispatch where needed. |
| Routes | `conf/routes.yaml` is the policy source. The exact `/api/v1/mcp` server route belongs to Go. Quart registers explicit Python blueprints. | Agent and outbound MCP client endpoints belong to Python. Generate the ingress, Vite, policy, OpenAPI and TS outputs affected by route additions. |
| Retrieval and generation | `retrieve_for_chat`, `LLMBundle`, chat stream and citation handling are already implemented. | Reuse scope checks and cite only sources returned by the authorized retrieval path. Preserve existing rerank limits. |
| SPA | React 18, Vite, React Router, TanStack Query, Zustand, shadcn/Radix, EN/ZH. React Flow is absent from the lockfile. | Lazy agent routes, schema-driven forms and the current citation renderer. Audit the React Flow v12 dependency candidate before use. |
| Inputs and documents | `httpx`, `openpyxl`, `python-docx` and `pypdfium2` are pinned. Current document, object, image and metadata flows already implement scope checks. | Reuse owned-object paths and existing packages when sufficient. Verify a real PDF writer or existing rendering path separately. PDFium reading alone does not provide report generation. |
| Tests | Strict pytest markers, test-only providers, real ingress integration, Vitest and Chrome CDP are available. | Freeze authored fixtures per slice and add binary/runtime evidence and cost-tagged live tests in plan 07-24. |

## Contract reconciliations

- The Phase 7 requirement text and R-28 determine the SSE event names. Historical E2E walkthroughs use different component event examples. The adapter emits the five documented workflow names plus the Fillup wait event with the established framing.
- R-31 maps API4Conversation and UserCanvasVersion to session and snapshot representations. A session can hold multiple immutable run IDs. A version association must be persisted explicitly so concurrent edits cannot change an accepted run.
- The older agent execution note mentions a 512 MiB cap. R-39 and the deployment environment docs both specify 256 MiB and 10 seconds by default. Use those defaults, test actual cgroup and runtime values, and leave R-39 open until execution proves the profile.
- The baseline Phase 7 scope uses legacy SSE and local stdio for outbound MCP. Support endpoint selection and decoding for the selected registered transport. The current protocol also documents Streamable HTTP and compatibility for legacy SSE. Server exposure stays with Phase 8. [MCP transports specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
- React Flow supplies keyboard handling and configurable labels for nodes and edges. Add keyboard-accessible palette and port actions, label states in both languages, and measure task completion in the devRag shell. [React Flow accessibility](https://reactflow.dev/learn/advanced-use/accessibility)
- The manager is trusted infrastructure and holds runtime control. Select an isolated runner-control plane, deny application and payload access to that control plane, and capture both Compose and runtime settings. Test effective seccomp, non-root, network and memory limits. [Docker Engine security](https://docs.docker.com/engine/security/) [Docker seccomp](https://docs.docker.com/engine/security/seccomp/) [Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/)

## Decisions for execution

- Reconcile Phase 7 with a known Phase 5 baseline before editing shared files. Phase 6 work may remain local. Use a dedicated Compose project and existing approved services for independent tests. Record the combined baseline before the exit run.
- Keep external capabilities on reviewed, tenant-granted endpoints and methods with per-call, per-run and operator caps. Keep Web, browser, translation, data adapters and stdio registrations opt-in. Use request/response contract fixtures for offline testing and evidence from an actual approved external MCP or tool for the roadmap criterion.
- Treat provider responses and retrieved text as untrusted observations. Expose user-visible status summaries and redacted inputs/outputs. Keep credentials and private model reasoning out of the contract.
- Audit package and image candidates, transitive changes, image digests, licenses, advisories and permissions in 07-01. Apply the project's existing dependency approval process at acquisition. Provider approval for an earlier phase is scoped to that phase.

## Validation Architecture

The plan directory contains a requirement-to-test matrix and per-task commands in [07-VALIDATION.md](07-VALIDATION.md). Unit fixtures isolate graph and schema behavior. Integration runs exercise actual MySQL, Redis, worker, ingress, document store and sandbox resources relevant to the slice. Browser tests drive published routes and normal controls. Real E2E evidence uses the deployed stack and real configured providers when a model or an external tool is part of the selected flow. Fake-provider tests preserve their offline classification. Attach origins, exact output assertions, inputs, resource caps and sanitized environment details to the closing evidence.
