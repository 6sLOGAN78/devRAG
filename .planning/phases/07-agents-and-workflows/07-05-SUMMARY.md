---
phase: 07-agents-and-workflows
plan: "05"
status: complete
completed: 2026-12-13
requirements-completed: [AGT-06, FLOW-08, FLOW-09, FLOW-13, FLOW-30, FLOW-31]
---

# Plan 07-05 — Cited Workflow Streaming

The mounted agent completion route runs Begin, Retrieval, Generate and Message against the version pinned to the caller's session. Retrieval reuses the existing tenant-authorized pipeline. Generate budgets context using the configured model and attributes its output only to sources retrieved during the run. Message and the final workflow event carry structured citations. SSE includes the documented lifecycle, stable message/session/invocation IDs and a terminal event. JSON uses the same runner and persistence.

The isolated Docker project on port 18087 built from this checkout and started Nginx, Quart, Go, a worker, MySQL, Valkey, Elasticsearch, MinIO and Mailpit. The ingress test planted and indexed source documents, matched the workflow citation to the direct retrieval result and compared streaming and JSON responses. It passed in 4.77 seconds with the approved test-only loopback model provider. The first ingress assertions passed before cleanup exposed a hard-coded database name. The test helper now uses MYSQL_DBNAME and removes test-owned canvas records.

Eight MySQL and Valkey integration tests passed, including workflow streaming, cancellation and denied foreign datasets. The Go tests and all seven CI gates passed. Ruff and Docker frontend compilation passed. Build and ingress logs are retained under the worktree's ignored ragflow-logs directory.

The test provider handled generation and embeddings locally. Phase 7 commercial-provider calls and charges were zero. The final real-model acceptance remains owned by 07-24.
