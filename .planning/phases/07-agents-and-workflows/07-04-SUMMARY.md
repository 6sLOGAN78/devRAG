---
phase: 07-agents-and-workflows
plan: "04"
status: complete
completed: 2026-12-12
requirements-completed: [AGT-01, AGT-02, AGT-03, AGT-04, AGT-05, AGT-07, AGT-37]
---

# Plan 07-04 — Scoped Agents, Versions and Sessions

The Quart agent routes support create, list, read, revision-checked save and delete. Version records are immutable and every session starts with a pinned version. Session queries and transactional deletes constrain agent, actor and source. Team members can open permitted drafts and keep their own sessions. Foreign IDs and private drafts return the standard not-found envelope.

The additive migration preserves legacy rows and leaves ownership ambiguous when their workspace is unknown. Such rows are unavailable to tenant-scoped routes. Soft deletion removes the agent from active queries and retains its version records. The model schema, Go entity, OpenAPI, TS types and ingress policy were regenerated.

Five integration tests passed against a dedicated MySQL 8.0.40 container using live scratch database migrations and normal Quart routes with a test principal resolver. They cover an additive upgrade and rerun, source and version association, foreign IDs, atomic bulk deletion and stale revision conflicts. The tests exposed and fixed an existing nested connection lifecycle problem in the membership lookup when called inside a write transaction. Ruff, generated schema and route checks, OpenAPI drift and frontend typecheck passed. The deployed Nginx end-to-end run is owned by 07-05.
