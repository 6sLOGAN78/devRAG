---
phase: 07-agents-and-workflows
plan: "02"
status: complete
completed: 2026-12-12
requirements-completed: [FLOW-01, FLOW-03]
---

# Plan 07-02 — Workflow DSL

Versioned JSON definitions round-trip their components, metadata, editor layout and documented top-level data. The codec normalizes missing legacy defaults. It validates known component descriptors and invalid edges, including nested cycles and cross-scope references, before any component factory can run. Decoded definitions and metadata are immutable.

The focused suite went from an incorrect error category for a dangling edge to 15 passing tests after reference checks were ordered ahead of edge-symmetry checks. Ruff passed on the DSL, registry and focused tests. The fixtures and implementation use the existing lock and require no additional dependency.

The decoder defines `obj.component_name`, `obj.params` and the optional Loop/Iteration `obj.subgraph` as the runtime-facing representation. Existing repository documents describe these concepts. They do not pin a native local fixture for nested encoding, so the authored golden fixture records this choice. Component execution and unavailable-component errors are owned by 07-03.
