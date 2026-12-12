---
phase: 7
slug: agents-and-workflows
status: planned
---

# Phase 7 — Model and Tool Evaluation

## Implementation

Use the repository Python Graph runtime with the existing tenant-scoped LLMBundle and retrieval path. Use the selected provider's tool interfaces where supported and a typed ReAct parser otherwise. Every branch validates schemas and remains within the configured run, call, token, round and deadline limits. The default AgentWithTools max_rounds is five. Count schema repair and supervisor work against a shared budget.

## Evaluation

| Dataset or scenario | Required result | Evidence owner |
|---|---|---|
| Authored document with a fixed answer, page and unrelated decoy | The four-node path returns the planted fact and opens the authorized original source. | 07-05, 07-24 |
| Two-round multi-tool query with a planted KB fact and distinct approved external fact | Both approved calls occurred within limits. The response uses the relevant observations and retains source identity. | 07-14, 07-15, 07-24 |
| Invalid schema, repeated tool call, malformed classification, budget exhausted | No undeclared call. Typed clarification, repair or bounded warning. No unauthorized cross-workspace source. | 07-07, 07-14 |
| Supervised agent with conflicting written instructions in returned content | Only the allowed child scope executes. Parent and child share the budget. No hidden state or credentials in messages. | 07-14, 07-24 |
| Opt-in web retrieval with local and web fixtures | Each snippet retains its origin. Opt-out makes zero web requests. Offline provider failure has a typed degraded state. | 07-16 |
| Image, Rewrite and Keyword fixture set | Type, provenance and failure behavior match each node schema. Approved live output passes the semantic fixture checks. | 07-19, 07-24 |

Use real provider records for E2E claims. Keep separate measurements for time to first output, total duration, completed rounds, rejected calls, cap outcomes and source correctness. Persist redacted counts and outcome codes tied to the run and immutable version.
