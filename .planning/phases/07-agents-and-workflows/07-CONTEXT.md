---
phase: 07-agents-and-workflows
status: ready-for-planning
created: 2026-12-12
---

# Phase 7 — Planning Context

<domain>

Build, run and debug workflow graphs and bounded agents, including approved tools, isolated code, and webhook-triggered runs with persisted histories. The five Phase 7 success criteria in the roadmap define acceptance.

</domain>

<decisions>

- **D-01:** Plan from the existing project specs and UI patterns. The user confirmed this on 2026-12-12. Repository documentation supplies the product specification and the existing devRag SPA supplies the design system.
- Use the documented Python runner for v1. The Go Eino mirror belongs to v2.
- Use the completed Phase 5 retrieval, citation, and workspace authorization contracts. Phase 6 can close independently and must retain its open verification items.

</decisions>

<canonical_refs>

- [Roadmap](../../ROADMAP.md)
- [Requirements](../../REQUIREMENTS.md)
- [Architecture decisions](../../DECISIONS.md)
- [Agent specifications](../../../docs/13-agents/)
- [Workflow specifications](../../../docs/14-workflows/)
- [Agent execution acceptance flow](../../../docs/21-end-to-end-flows/agent-execution.md)
- [Webhook execution acceptance flow](../../../docs/21-end-to-end-flows/workflow-execution.md)
- [Agent UI specification](../../../docs/02-frontend/agent-ui.md)
- [Execution sandbox security](../../../docs/20-security/file-security.md)

</canonical_refs>

<deferred>

- Go agent and DAG mirrors follow the requirements' v2 scope. The Go MCP server surface and external Phase 8 API integrations remain in Phase 8.

</deferred>

The research, contracts and UI specification record proposed defaults where the project documentation leaves a choice open. They do not record further user approvals.
