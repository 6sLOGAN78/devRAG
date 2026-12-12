---
phase: 7
slug: agents-and-workflows
status: planned
nyquist_compliant: false
wave_0_complete: false
created: 2026-12-12
---

# Phase 7 — Validation Strategy

## Execution environment

Use the existing strict pytest tiers, Vitest projects, Go tests, Chrome CDP and disposable Compose test projects. Reuse Phase 5's working baseline as recorded in 07-01. The closing run uses a single named combined revision, preserves Phase 6 evidence and never removes a shared stack's volumes. Run focused tests before completing each task and the union of focused tests after a wave. Record time-to-feedback with the exact environment. Check the full test suite before phase verification.

## Requirement and task verification map

Task 1 of plans 02–24 creates the named fixtures and checks their intended failure. Task 2 uses the same commands and adds generated/build checks when files require them. The commands below are the Task 1 samples. Each plan specifies its Task 2 command, including route/schema drift and additional frontend checks where applicable. All tests are **pending execution**.

| Plan | Wave | Requirements | Boundary | Test samples for both tasks |
|---|---:|---|---|---|
| 07-01 | 1 | Execution baseline | T-07-01-01 | `git diff --check && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python scripts/ci/check_generated.py && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python scripts/export_openapi.py --check` |
| 07-02 | 2 | FLOW-01, FLOW-03 | T-07-02-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_dsl.py` |
| 07-03 | 3 | FLOW-02, FLOW-05, FLOW-06, FLOW-07, FLOW-37, TEST-06 | T-07-03-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_graph.py && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_graph_benchmark.py` |
| 07-04 | 4 | AGT-01, AGT-02, AGT-03, AGT-04, AGT-05, AGT-07, AGT-37 | T-07-04-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_resources.py` |
| 07-05 | 5 | AGT-06, FLOW-08, FLOW-09, FLOW-13, FLOW-30, FLOW-31 | T-07-05-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_stream.py` |
| 07-06 | 6 | UI-27, UI-28 | T-07-06-01 | `npm --prefix web run test -- --run src/pages/agent/canvas/canvas.test.tsx` |
| 07-07 | 7 | FLOW-04, FLOW-10, FLOW-11, FLOW-17, FLOW-18 | T-07-07-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_branches.py && npm --prefix web run test -- --run src/pages/agent/forms/branch.test.tsx` |
| 07-08 | 7 | FLOW-19, FLOW-20, FLOW-21 | T-07-08-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_transformations.py && npm --prefix web run test -- --run src/pages/agent/forms/transforms.test.tsx` |
| 07-09 | 8 | FLOW-14, FLOW-15, FLOW-16 | T-07-09-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_loops.py && npm --prefix web run test -- --run src/pages/agent/forms/loops.test.tsx` |
| 07-10 | 9 | FLOW-29, FLOW-32 | T-07-10-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_checkpoint.py` |
| 07-11 | 10 | FLOW-24, FLOW-33, FLOW-34 | T-07-11-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_resume.py && npm --prefix web run test -- --run src/pages/agent/canvas/fillup-panel.test.tsx` |
| 07-12 | 7 | AGT-08, AGT-09, AGT-10 | T-07-12-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_templates.py && npm --prefix web run test -- --run src/pages/agents/templates.test.tsx` |
| 07-13 | 11 | AGT-11, AGT-12, AGT-13, AGT-38, UI-30 | T-07-13-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_trace_debug.py && npm --prefix web run test -- --run src/pages/agent/canvas/run-debug-sheet.test.tsx` |
| 07-14 | 12 | AGT-14, AGT-15, AGT-16, AGT-17, AGT-18, AGT-20, AGT-21, AGT-22, AGT-23, AGT-39, FLOW-12, LLM-33 | T-07-14-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_tool_turns.py && npm --prefix web run test -- --run src/pages/agent/forms/agent-tools.test.tsx` |
| 07-15 | 14 | AGT-19, MCP-03, FLOW-35, FLOW-36 | T-07-15-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_mcp.py && npm --prefix web run test -- --run src/pages/agent/forms/mcp-tools.test.tsx` |
| 07-16 | 13 | AGT-24, AGT-25, AGT-26, AGT-27, AGT-28, AGT-33, RETR-21 | T-07-16-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model' test/unit_test/test_agent_search_tools.py && npm --prefix web run test -- --run src/pages/agent/forms/search-tools.test.tsx` |
| 07-17 | 14 | AGT-29, AGT-30, AGT-31, AGT-32 | T-07-17-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_utility_tools.py && npm --prefix web run test -- --run src/pages/agent/forms/data-tools.test.tsx` |
| 07-18 | 14 | FLOW-25, FLOW-26 | T-07-18-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_external_nodes.py && npm --prefix web run test -- --run src/pages/agent/forms/external-nodes.test.tsx` |
| 07-19 | 11 | FLOW-22, FLOW-23, FLOW-28 | T-07-19-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_artifact_nodes.py && npm --prefix web run test -- --run src/pages/agent/forms/artifact-nodes.test.tsx` |
| 07-20 | 10 | AGT-35, DEPLOY-07, SEC-07, TEST-07, TEST-09 | T-07-20-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_sandbox_rpc.py && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_sandbox_security.py` |
| 07-21 | 13 | AGT-34, FLOW-27, UI-31 | T-07-21-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_code_flow.py && npm --prefix web run test -- --run src/pages/agent/forms/code.test.tsx` |
| 07-22 | 15 | UI-29, UI-32 | T-07-22-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_share_flow.py && npm --prefix web run test -- --run src/pages/agent/canvas/node-forms.test.tsx` |
| 07-23 | 16 | AGT-36 | T-07-23-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration/test_agent_webhook.py` |
| 07-24 | 17 | E2E-10, E2E-11 | T-07-24-01 | `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_workflow_e2e.py && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_workflow_browser.py && UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases/test_agent_webhook_e2e.py` |

The acquisition checkpoints in 07-06, 07-15, 07-18 through 07-21 check 07-DEPENDENCIES.md and carry forward the actual approval for that scope when needed. The 07-24 provider checkpoint checks test collection and runtime ceilings before the live task. These approvals remain separate from automated checks.

## Roadmap acceptance

| Criterion | Fixture and observable outcome | Evidence owners |
|---|---|---|
| 1 — Build and run a cited workflow | Upload and parse the authored two-page fixture, build Begin → Retrieval → LLM → Message in the actual SPA, connect by drag/drop and keyboard, reopen after save and run through ingress. Capture the planted answer, visible node event statuses and source ID/page. Reject invalid graph and unknown component via the normal save/run API. | 07-02 to 07-06 and 07-24 |
| 2 — Agent tool loop | Combine one authorized local KB fact with an approved real external MCP/tool fact in bounded rounds. Record the two observations, tool schemas, scoped child invocation and final answer. Verify tool/repair/child caps and the exhaustion warning. | 07-14 to 07-17 and 07-24 |
| 3 — Branch, iterate, pause and resume | One branch fixture verifies priority and skipped paths. Use a join with two truly concurrent ready nodes, capped Loop and Iteration, and restart while waiting at Fillup. Verify approved resume and duplicate/cancel contention using persisted data. | 07-07 to 07-11 and 07-24 |
| 4 — Run isolated code | Start the real sandbox profile. Run an authored arithmetic example through Code and the tool binding. Attach effective non-root, no-new-privileges, seccomp, network and resource settings, benign rejected network attempt, memory ceiling, timeout and cleanup evidence. | 07-20, 07-21 and 07-24 |
| 5 — Immutable webhook and trace | Deliver a valid signed request through ingress, then edit the saved draft before controlled worker dispatch. Observe the old version's exact output, persisted times and scoped log/version/session UI. Repeat delivery and verify one run. Reject unauthorized callers. | 07-10, 07-13, 07-23 and 07-24 |

## Suite commands at exit

Run from repo root after preflight and bringing up the required profiles in the disposable execution project.

```sh
UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'unit and not live_model'
UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'integration and not live_model' test/integration
UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -q -m 'e2e and not live_model' test/testcases
UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python scripts/ci/run_all.py
UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python scripts/export_openapi.py --check
go test -race ./internal/...
go test -tags=integration,e2e ./...
npm --prefix web run test -- --run
npm --prefix web run build:check
```

If a pre-existing unrelated suite gate requires an unavailable service, record the exact command and failure in exit evidence. Run the dedicated Phase 7 matrix with the available prerequisites and keep any affected criterion open. Run `test_agent_workflow_live.py` separately with `-m live_model` and the authorized, enforced ledger. Record each named adapter's status, including approved live results and missing credentials, without counting fixture passes as actual remote usage. Confirm that E2E-10 and E2E-11 each used real application services.

## User and operator checks

Check EN/ZH labels, keyboard add/connect/save/run, narrow view at 320 px, focus return, 200% zoom, dark mode, reduced motion and continued trace visibility. Repeat the documented agent and webhook journeys from published routes. Have an operator confirm the sandbox deployment/limits and record precise external provider and acquisition approvals where applicable. Record actual status in the verification report.

## Sign-off

- [x] All 92 assigned requirement IDs have a named owning plan.
- [x] Each planned task has a command or an explicit execution prerequisite with a named check.
- [ ] Wave 0 fixture and runtime prerequisites are exercised.
- [ ] Captured focused test, real-stack and browser evidence meet the roadmap criteria and the feedback targets recorded at baseline.
- [ ] Nyquist execution audit completed.
