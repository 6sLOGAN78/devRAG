---
audit: R1-phase5-backend
reviewed: 2026-12-22
scope: git diff 14e3954 72a7c54 -- api rag common conf docker scripts internal (plans 05-08..05-28)
depth: deep (call chains traced into dialog_service, dialog_datasets, tenant_scope, llm_service, chat_model, url_guard, es_conn, Quart asgi)
files_reviewed_list:
  - api/apps/__init__.py
  - api/apps/restful_apis/chat_session_api.py
  - api/apps/restful_apis/completion_api.py
  - api/apps/route_policy_gen.py
  - api/apps/service_errors.py
  - api/apps/sse_frames.py
  - api/db/services/chat_turn_reference.py
  - api/db/services/chat_turn_service.py
  - api/db/services/conversation_redaction.py
  - api/db/services/conversation_service.py
  - api/db/services/llm_service.py
  - api/db/services/retrieval_service.py
  - common/settings.py
  - conf/routes.yaml
  - conf/service_conf.yaml.template
  - docker/.env.example
  - docker/Dockerfile.deepdoc
  - docker/docker-compose-base.yml
  - docker/docker-compose.dev.yml
  - docker/docker-compose.yml
  - docker/nginx/proxy.conf
  - internal/common/route_policy_gen.go
  - rag/nlp/search.py
  - rag/prompts/citations.py
  - rag/prompts/generator.py
  - rag/svr/progress.py
  - scripts/clean_room.sh
  - scripts/preflight.sh
  - scripts/provision_deepdoc.py
  - scripts/wait_stack.sh
findings:
  critical: 0
  high: 1
  medium: 4
  low: 6
  total: 11
status: issues_found
---

# Phase 5 backend audit (R1): retrieval and cited chat

**Reviewed:** 2026-12-22
**Commit range:** `14e3954..72a7c54`. The Phase 5 chat files (`completion_api.py`, `chat_session_api.py`, `chat_turn_service.py`, `chat_turn_reference.py`, `conversation_service.py`, `citations.py`) have not changed between `72a7c54` and `HEAD`, so the line numbers below are valid at `HEAD`.
**Method:** I read every changed source file. I also read the code they call, beyond the diff: `dialog_service`, `dialog_datasets`, `tenant_scope`, `auth_service`, `llm_service`, `chat_model`, `rerank_model`, `url_guard`, `es_conn.update`, and the installed Quart 0.20 `asgi.py`/`wrappers/response.py`. I reproduced the citation overflow in the project venv. I dropped findings I could not prove from the code. One example: I first suspected TEI SSRF or unreachability, but `http://tei:80` is the provider's `default_base_url` and skips the guard by design, so that finding is out.

## Summary

The tenant-isolation and sharing rules hold. I traced D-08..D-11 and D-23..D-26 end to end and found no hole:
- Sessions are filtered by `dialog_id` and `user_id`.
- Every route goes through `load_visible_assistant`, which builds its scope from the assistant row's tenant.
- Read-time redaction checks dataset visibility per reader.
- Chat retrieval uses only the reader's usable dataset ids.
- Narrowing is refused while other members have sessions, and it is serialised against session creation with `FOR UPDATE`.
- Deleting an assistant cascades to its sessions in one transaction.

Rerank fails closed. The unchecked `DocStoreConnection.update` in `progress.py` is now checked inside the transaction. The diff has no stubs, TODOs or mocked production stages.

The real defects are in turn lifecycle and robustness, not in authorisation:
- A Stop (or disconnect) during retrieval/rerank leaks the per-session turn lock for about 5.5 minutes. This is the top finding.
- Some exceptions skip the lock release entirely.
- The streaming path runs blocking DNS on the event loop.
- A turn whose hits all fall outside the token budget gets an ungrounded, uncited model answer.

## High

### H-01: Stop or disconnect during retrieval leaks the turn lock for about 330 s and leaves an orphan user message
**Files:** `api/apps/restful_apis/completion_api.py:115`, `api/db/services/chat_turn_service.py:248`, `api/db/services/chat_turn_service.py:121-123`, `api/db/services/conversation_service.py:181`
**Confidence:** high

**What happens:**
1. `prepare_turn` runs in `PROVIDER_EXECUTOR` through `await run_blocking(...)`. Inside it, it acquires the Valkey turn lock (TTL = `stream_deadline_seconds + 30` = 330 s), appends the user message, embeds, searches and reranks. It calls `lock.renew()` just before returning.
2. Quart cancels the request task on `http.disconnect` (`quart/asgi.py:68-71`, `request_task.cancel()`). The frontend's Stop (`web/src/hooks/use-chat-request.ts:83`) and unmount both call `AbortController.abort()` at any time, including before the first byte.
3. On cancellation, `run_blocking` stops waiting but the worker thread keeps going (documented in `api/utils/blocking.py`). The returned `TurnPlan` and its lock are dropped. Nobody calls `persist_*` or `lock.release()`.
4. The first-token wait (`completion_api.py:121-130`) has a `BaseException` handler that submits `persist_partial`. The `prepare_turn` await has none. The non-streaming path (`chat_turn_service.py:248`) has the same gap.

**Failure scenario:** the assistant has rerank on (the gate configuration; R-219 measured about 6.2 s p50 for 16 CPU candidates). The user asks a second question in an existing session and presses Stop while the UI shows "thinking":
- Every later question in that session gets `409 turn_in_progress` until the lock expires, about 330 s after `prepare_turn` finishes.
- The session keeps a user message with no assistant reply, which breaks D-14's "stop keeps the partial answer" expectation.

**Second path, same cause:** after the first token arrives, the handler returns the `Response`. If the disconnect lands before `_send_response` enters `async with response.response` (`asgi.py:122-145`), the `_stream_body` generator never starts. Its `finally` (persist plus release) never runs, because an unstarted async generator runs no code when it is closed.

**Fix:** guard the hand-off so that a cancelled caller still settles the plan:
```python
future = loop.run_in_executor(PROVIDER_EXECUTOR, prepare_turn, settings, principal, body)
try:
    plan = await asyncio.wait_for(asyncio.shield(future), timeout=...)
except BaseException:
    future.add_done_callback(lambda f: (not f.cancelled() and f.exception() is None)
                             and DB_EXECUTOR.submit(chat_turn_service.persist_partial, f.result(), ""))
    raise
```
Apply the same guard in `async_complete_turn`. For the second path, start the generator before returning, or record "plan owned by body" and release in a response `call_on_close`/after-request hook when the body never ran. Add an integration test: abort the request during rerank, then post a second turn in the same session and assert it does not get 409.

## Medium

### M-01: Work done before the `try/finally` in `persist_partial`/`persist_failed` can skip the lock release. A model reply with very long marker digits triggers it.
**Files:** `rag/prompts/citations.py:50,54,74`; `api/db/services/chat_turn_service.py:178,209-210,228-229`; `api/apps/restful_apis/completion_api.py:98-111`
**Confidence:** high on the mechanism (reproduced); medium on likelihood

**Cause:** `canonicalise` and `valid_indices` call `int()` on an unbounded `\d+` capture. Python 3.13 limits integer string conversion to 4300 digits. Reproduced in the project venv:
`canonicalise('x [' + '1'*5000 + ']', 3)` raises `ValueError: Exceeds the limit (4300 digits)`.

**Chain:**
1. `finalise` raises `ValueError`, which goes to the `except Exception` branch.
2. That branch calls `persist_failed`. `persist_failed` calls `canonicalise` on the same text before its `try`, so it raises again from inside the handler.
3. The outer `finally` submits `persist_partial`. It also calls `canonicalise` before its `try`, and raises inside the executor where nobody observes it.

**Result:**
- No assistant message is stored.
- The stream ends with no error frame and no `[DONE]`, which breaks the 05-CONTRACTS section 4 frame rule.
- The turn lock is never released, so the session is blocked for about 330 s.

**Trigger:** the user controls the question (up to 8000 characters) and the assistant's `max_tokens` (up to 8192). Asking the model to repeat a bracketed run of 4300+ digits is enough. So is a chunk that contains one, because chunk text is part of the prompt.

**Fix:**
- Bound the captures to `\d{1,6}` in `MARKER`, the normalisation regex and the bracket regex.
- In `persist_partial` and `persist_failed`, move all computation inside the `try` so that `plan.lock.release()` always runs:
```python
def persist_failed(plan, text=""):
    try:
        answer = canonicalise(text, len(plan.used_chunks))
        ...
        _store(plan, final)
    finally:
        plan.lock.release()
```

### M-02: Blocking `getaddrinfo` on the Quart event loop in the streaming chat path
**Files:** `api/db/services/chat_turn_service.py:152-157` (`events`), `api/apps/restful_apis/completion_api.py:119-121,76-82`, `rag/llm/chat_model.py:281`, `common/net/url_guard.py:65`
**Confidence:** high

**Cause:** `events()` drives `LLMBundle.async_chat_streamly` on the request's event loop. Before every attempt, `LiteLLMBase._attempt` calls `_check_target`, which calls `validate_base_url`/`assert_unchanged`, which call `socket.getaddrinfo`. That lookup is synchronous and has no timeout. The guard's own docstring says "callers run it inside their bounded executor". Phase 5 is the first code to call the async chat driver directly from the Quart loop. The `async_complete_turn` path has the same problem.

**Scenario:** any workspace using a chat model with a non-default base URL (Ollama, a self-hosted OpenAI-compatible server, Azure). The OpenRouter/OpenAI defaults skip the guard, which is why the gate did not catch this. A slow or unreachable DNS server stalls the whole API worker, including health checks and every other tenant's streams, for the resolver timeout (seconds per attempt, repeated on retries).

**Fix:** in `_check_target`, run the validation in a bounded executor, for example `await run_blocking(PROVIDER_EXECUTOR, validate_base_url, ...)`. Alternatively, validate once in `prepare_turn` (which already runs in a thread) and pass the `ValidatedUrl` into the driver.

### M-03: Hits that all fall outside the token budget produce an ungrounded, uncited answer instead of the empty response
**Files:** `api/db/services/chat_turn_service.py:142-146`, `api/db/services/chat_turn_service.py:86-97` (`_prompt`), `rag/prompts/generator.py:139-145`
**Confidence:** high on the code path; medium on frequency

**Cause:**
1. `empty` is decided only from `not hits` (line 132).
2. If retrieval returns hits but `build_context` keeps none, `used` is `()`. That happens when `token_budget` is 0 or every chunk is larger than the remaining budget.
3. `assemble_prompt` then drops the knowledge block and the citation rules. With the default empty `system`, it uses `_PLAIN_SYSTEM`: "You are a helpful assistant. Answer clearly and directly."
4. The model is called and answers from its parametric knowledge, with no citations, and `insert_missing` is skipped.

**Scenario:** an unknown model meta has an 8192-token context with completion capped at 4096. Add an 8000-character system prompt and a long question (CJK text runs about 1 token per character), or a chunker configured for large chunks. The answer is presented as a RAG answer but is ungrounded. That violates D-15 and the core value ("accurate, cited answer").

**Fix:** treat `hits and not used` as empty and take the configured empty response, or refuse with a typed 409 (`context_too_small`). Never call the model without the knowledge block when the assistant has datasets bound.

### M-04: An assistant can end up bound to datasets with different embedding models, so every turn fails with 400 `embedding_mismatch`
**Files:** `api/db/services/dialog_datasets.py:53-61,73-79`, `api/db/services/dialog_service.py:327`, `api/db/services/knowledgebase_service.py:489-523`, `api/db/services/retrieval_service.py:296-306`
**Confidence:** medium-high

**Cause:** `requested_datasets` checks that the requested ids share one embedding model, but nothing checks them against the `kept` ids. Those are the bound datasets the saver cannot open, which D-25 keeps. Separately, a dataset's `embd_id` can still change while it has no documents.

**Scenarios:**
- **(a) Hidden kept dataset.** A team assistant is bound to team dataset X (model m1). X's creator later makes X private. An admin edits the assistant to bind Y (model m2). The final list is `[X, Y]`. For X's creator, both are usable, and `retrieve_for_chat` raises `embedding_mismatch` (400) on every turn. The admin cannot remove X because they cannot see it.
- **(b) Model swap after binding.** An empty dataset bound alongside another one has its embedding model changed. Every reader who can open both gets 400 on every question.

**Fix:**
- In `next_kb_ids`, refuse a save whose merged live set spans more than one `embd_id`.
- In `update_dataset`, refuse an `embd_id` swap while the dataset is bound to an assistant whose other datasets use a different model.
- Alternatively, at chat time, restrict retrieval to the datasets matching the first usable dataset's model and count the others in `notice.unavailable_datasets`.

## Low

### L-01: The session is created before the rate guard, so throttled or failed turns still create sessions
**File:** `api/db/services/chat_turn_service.py:114-121`
**Confidence:** high
**Issue:** with `session_id` omitted, `create_session` commits before `chat_rate_guard`. A rate-limited caller still creates one named session per request. `POST /chats/{id}/sessions` has no limit or per-user cap. A turn that then fails in retrieval also leaves the session and the user message behind.
**Fix:** run `chat_rate_guard` before creating the session. Consider a per-user session cap.

### L-02: Stopped-answer persistence is fire-and-forget, and its errors are never logged
**File:** `api/apps/restful_apis/completion_api.py:111,129`
**Confidence:** high
**Issue:** `DB_EXECUTOR.submit(persist_partial, ...)` discards the `Future`. A database error or a `NOT_FOUND` (session deleted mid-turn) silently loses the stopped answer that D-14 says must survive a refresh.
**Fix:** add a done-callback that logs `type(exc).__name__` with the chat and session ids.

### L-03: Races between settle paths can overwrite a stored complete answer and double-count usage
**File:** `api/apps/restful_apis/completion_api.py:84-111`
**Confidence:** medium
**Issue:**
- If `run_blocking(persist_complete, timeout=20)` times out, the `except ServiceError` branch queues `persist_failed` while the complete write is still running. Both take `FOR UPDATE`, and the last writer wins, so the stored message can flip to `failed`.
- A disconnect during `persist_complete` does the same with `persist_partial` (`stopped`, cited subset only). `persist_partial` also calls `add_used_tokens` even though the bundle already reported the stream's real usage.
**Fix:** set a `settled` flag on the plan or lock that the first settle path claims atomically, and have the later paths do nothing.

### L-04: The stored `finish` value is misclassified in edge paths
**File:** `api/apps/restful_apis/completion_api.py:70,128-129,136`
**Confidence:** medium
**Issue:**
- When Quart's `response.timeout` (same value as the stream deadline) fires, it cancels the body. The `finally` stores `stopped`, not `failed`. Finalise and persist after a long stream have only about 0.25 s left before that timeout.
- A non-`ServiceError` exception while waiting for the first token is stored as `stopped`, with estimated usage counted.
- In the empty-response branch, `pieces` is never appended, so a disconnect after the empty-text delta stores `""` as `stopped`.
**Fix:** give the body timeout headroom (deadline plus finalise budget). Map unexpected exceptions to `persist_failed`. Append `plan.empty_text` to `pieces`.

### L-05: Bare `[N]` in prose is rewritten into a citation
**File:** `rag/prompts/citations.py:60`
**Confidence:** high (behaviour verified: `'see [1]'` becomes `'see ##1$$'`)
**Issue:** a markdown footnote, reference-style link or list reference such as "step [2]" becomes a citation to chunk 2. The model's own 1-based numbering also causes off-by-one citations.
**Fix:** normalise only `[ID:N]`. Leave bare `[N]` alone, or convert it only when no canonical marker exists.

### L-06: Deleting a session or assistant mid-turn ends the stream without an error frame or `[DONE]`
**Files:** `api/db/services/chat_turn_service.py:188-200`, `api/apps/restful_apis/completion_api.py:89-92`
**Confidence:** medium
**Issue:**
1. `_store` re-raises `NOT_FOUND` from `append_assistant_message`. In `_stream_body`, `persist_complete` raises, the code enters `except ServiceError` and calls `persist_failed`, and that raises the same `NOT_FOUND` from inside the handler.
2. The generator then aborts. That breaks the frame contract, and the `finally` submits another `persist_partial` that also fails silently.
**Fix:** treat `NOT_FOUND` in `_store` as "nothing to persist", and always emit `error_frame` plus `DONE` from a single place.

## Verified as correct (no finding)

- **D-11 / D-19 sessions:** `_session` filters `id`, `dialog_id` and `user_id`. Every session route calls `load_visible_assistant`, whose scope comes from the dialog row's tenant (`scope_for_tenant`). Another tenant's or another user's ids get the single 404 body. A `tenant_id` in the request body that does not match gives 404.
- **D-10 / D-25 retrieval and redaction:**
  - `resolve_for_chat` computes the usable ids per reader.
  - `retrieve_for_chat` filters `Knowledgebase.tenant_id`.
  - The ES search passes `index_name(tenant)` and `dataset_ids`.
  - `insert_missing` is scoped the same way.
  - `redact_messages` replaces chunks from datasets the reader can no longer open with `{index, unavailable: true}` and filters `doc_aggs`.
  - The notice is computed per reader.
  - With no usable dataset the turn gets 409 `datasets_unavailable`.
- **D-23 / D-24 / D-26:** narrowing counts distinct non-creator users with sessions under the row lock, and `create_session` takes the same `FOR UPDATE`. `can_manage_assistant` grants owners and admins rights only on `team` assistants. Delete removes all sessions in one transaction.
- **Citations:** prompt `ID: n` equals the position in `built.used`. `used_hits` keeps the same order. `reference()` assigns `index` by that position, and stopped turns keep only the cited sparse subset (contract-compliant). Out-of-range `##N$$`/`[ID:N]` markers are dropped, and code spans are untouched.
- **Rerank:** `guarded` turns any failure, a wrong score count or a non-finite score into 502 `rerank_unavailable`. A removed rerank model gives 409 `model_unavailable`. The cap comes from settings (16).
- **D-22:** `progress._transition` now fails closed on a `False` update, inside the row-locked transaction. Errors are caught per document by the roll-up loop. Residual note, not a finding: `update_by_query(conflicts="proceed")` counts version conflicts as success. This relies on document switching taking the same `Document` row lock, which I did not verify (it is outside this diff).
- **SSE:** frame envelope, `reference: null` on deltas, the final frame (`notice`, `usage`, `finish`), and `[DONE]` on all handled paths. Before the first byte, errors are normal HTTP envelopes. Nginx `/api/v1/chat/completions` has a 3600 s read timeout and buffering off.
- **No stubs, TODOs or mocks** on production paths in the diff. The only bare `pass` is in `scripts/probe/time_rerank.py`, a one-off probe.
- **Out of scope but noted:** an API token resolves to the workspace owner's `user_id` (Phase 3 design, `auth_service._principal_for_token`), so a token can read the owner's private assistants and sessions. This is consistent with D-26 Phase 3, but worth re-confirming against D-11.

## Verdict

**Not clean.** No cross-tenant or private-data leak was found; the sharing and redaction rules are implemented as decided. H-01 should be fixed before calling the Stop feature (D-14, criterion 2) done: an ordinary Stop during rerank locks the session for about 5.5 minutes. M-01 and M-03 should follow, since they are a lock-leak or contract-break path and an ungrounded-answer path. M-02 affects any non-default provider deployment. The low items are robustness clean-ups.

---
_Reviewer: Claude (gsd-code-reviewer), read-only audit; no source modified, nothing committed._
