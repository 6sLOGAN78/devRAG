# Phase 7 — Execution Baseline

Captured 2026-12-12 from baseline commit `68d0887`. Phase 7 uses branch `gsd/phase-07-agents-and-workflows` in the sibling `devRAG-phase7` worktree. The original checkout has 100 status entries, including open Phase 6 provider and OpenDataLoader evidence, as well as earlier UAT records. Those changes belong to the original checkout. Phase 5 was accepted at `64c8be1`. Its existing retrieval, source viewer, session SSE, and rerank behavior form this baseline. [Phase 5 Verification](../05-retrieval-and-cited-chat-core-value-gate/05-VERIFICATION.md)

## Reproduce

Use the existing lock-matched Python environment during local tests. Set `UV_PROJECT_ENVIRONMENT` to the original checkout's `.venv` and use `uv run --no-sync`. The execution branch has the same Python and web lock hashes as the baseline.

| Check | Result |
|---|---|
| `git diff --check` | Clean |
| `uv run --no-sync python scripts/ci/check_generated.py` | Passed against the clean worktree |
| `uv run --no-sync python scripts/export_openapi.py --check` | Passed against the clean worktree |
| `pytest -q -m unit` on `test_citations.py`, `test_tenant_scope.py`, `test_route_policy.py`, `test_sse_frames.py`, `test_retriever_unit.py` in `test/unit_test` | 151 passed in 3.65 seconds |
| Read-only existing-stack `/api/v1/system/ping` and `/api/v1/system/healthz` | 200 with the expected envelopes. Confirms availability of the running service only. |

| File | SHA-256 |
|---|---|
| `conf/routes.yaml` | `d7addab755dec8ac3bdc96d1b6db59e2565e82870ad8278fbf403db106d7b5ff` |
| `conf/schema.json` | `6819f2d9b305a326a65b5a0044ae7cac09dde0cc558b576505cabc736debd12a` |
| `web/openapi/openapi.json` | `c765ddf6c49e9c3895bf35415c08bf8a62ae313d81000f23daf4a2fadbc654c0` |
| `web/src/interfaces/openapi.d.ts` | `a836aac939444d1635e65640188619fb3b413263120214b6dd32eed209f5ef91` |
| `uv.lock` | `eb2d16cae34e3d893b2f1261be215a18d3a3c0f276e4b0aef3ae8e9ace2ea016` |
| `web/package-lock.json` | `5b48fac2cb58a1782a4fe611106f9003834a58b8ddeacc988cfeed9789d65796` |

## Runtime

Docker 29.10.2 with cgroup v2 and systemd. The running `devrag-stack` contains the application, worker, MySQL, Valkey, Elasticsearch, MinIO, TEI, DeepDoc and Mailpit. Its local app image has digest `sha256:a1f727e8bd1d1a97895efe5816bcf78b4d147ded8953745d5fe78aca091e3330`. The MySQL 8.0.40, Valkey 8, Elasticsearch 8.11.3 and TEI 1.9.4 images are already cached. The host has 15,677 MiB RAM, 2,800 MiB available, 7 MiB unused swap and roughly 7 GiB free on the workspace volume in the initial sample. Node 22.23.4, npm 10.8.2, uv 0.9.18 and Chrome 159.0.8154.58 are available locally.

Use `devrag-phase7` for a test Compose project with isolated volumes and distinct loopback port bindings. The current project uses host ports 8088, 8443, 3306, 6380, 6381, 8025, 9000, 9001, 9200 and 9390. Start only the services each slice needs. Recheck available memory and disk before the combined Phase 7 integration stack. Use generated fixture credentials and keep the live provider selection outside ordinary test runs. No new containers, installs, provider invocations, or application deployment were required for this baseline.
