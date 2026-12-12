---
phase: 07-agents-and-workflows
plan: "03"
status: complete
completed: 2026-12-12
requirements-completed: [FLOW-02, FLOW-05, FLOW-06, FLOW-07, FLOW-37, TEST-06]
---

# Plan 07-03 — Headless Graph and Inputs

Added the serial Python Graph, an implementation registry supplied by trusted runtime code, Begin input validation, versioned invocation state and typed variable resolution. The runner traverses the part of the DAG reachable from Begin. Every run builds components and state independently. Caller-owned system values take precedence over any similarly named saved draft fields. The service layer owns dataset and file authorization before creating RunInputs.

The focused graph and DSL suite passed 22 tests. The benchmark checked exact path length, output and unique invocation IDs across nine runs per size on an Intel i5-13500H. Four nodes took 0.014 ms median and 0.032 ms max. Sixty-four nodes took 0.110 ms median and 0.132 ms max. These local samples measure in-memory scheduling with no I/O. Ruff passed for the agent package and workflow tests.

The components executed by the runner tests are fixtures. Retrieval, generation, streaming adapters and real-stack acceptance remain planned work.
