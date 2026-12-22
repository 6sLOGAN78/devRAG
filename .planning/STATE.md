---
gsd_state_version: 1.0
milestone: v1.0
milestone_name: milestone
status: executing
stopped_at: Phase 6 local and selected live evidence advanced. Remaining configured cloud parser services, continuous live OpenDataLoader journey, and final human acceptance are open.
last_updated: "2026-12-20"
last_activity: 2026-12-20 -- Phase 6 real vision, enrichment, RAPTOR, résumé, cited answers and hybrid retrieval passed
progress:
  total_phases: 8
  completed_phases: 5
  total_plans: 176
  completed_plans: 173
  percent: 98
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-10-05)

**Core value:** A user can upload a document into a knowledge base and get an accurate, cited answer to a question about it, end-to-end through the real pipeline (parse, chunk, embed, index, hybrid retrieve, rerank, generate), with no mocked stages.
**Current focus:** Phase 6 remaining real optional backend verification and final exit gate.

## Current Position

Phase: 6 (deep-parsing-and-chunking-breadth) — EXECUTING
Plan: 28 of 30. Plans 01–27 are functionally complete.
Status: Plans 06-28 and 06-29 passed local verification. Actual OpenRouter figure/picture/DOCX captions, enrichment, RAPTOR, résumé, and cited answers passed, including real BGE-M3 embeddings and local TEI reranking. Tencent LKEAP, SoMark, PaddleOCR, Mistral, the continuous OpenDataLoader journey, real PPTX caption confirmation and final acceptance remain open.
Prior checks: All six Phase 5 UAT checks are complete. The user accepted Phase 5 and its validation exceptions on December 11, 2026. The user accepted the Phase 4 PDF page cap and shared text-block highlights. All three Phase 4 clean-room runs passed and B-36 is resolved.
Current checkpoint: `06-GATE-LOG.md` records 585 Phase 6 local passes, full unit and web passes, and the selected real checks. The new $1 / six-parser approval has $0.578 reserved, $0.01145779 reported successful spend, 2/6 new parser submissions, and 6/6 vision requests. Historical 9/8 parser exception retained.
Last activity: 2026-12-20. Reclaimed Docker build cache, verified OpenDataLoader against a real one-page PDF and replayed the result through the worker. Restored existing Docker services, fixed invalid vision registration PNG and implemented opt-in Office image captions. Rebuilt app and worker with healthy regular Compose profiles. All 1,017 ordinary E2E and 57 local ingress tests passed. The sustained executor gate passed after all 1,017 ordinary E2E tests on one worker with DEV_EXECUTOR_MEM_LIMIT=768m in local docker/.env (382.6 MiB peak). An unmetered Models save failed outside the relay. No incremental charge appeared in the key report. See 06-GATE-LOG.md before any further live run.

Progress: 173 of 176 currently planned execution plans functionally complete. Phase 6 is at 27 of 30.

## Performance Metrics

**Velocity:**

- Total plans completed: 52
- Average duration: - min
- Total execution time: 0.0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 1 | 24 | - | - |
| 2 | 28 | - | - |

**Recent Trend:**

- Last 5 plans: -
- Trend: -

*Updated after each plan completion*
| Phase 01 P01 | 15min | 2 tasks | 4 files |
| Phase 01 P03 | 30min | 3 tasks | 17 files |
| Phase 02 P12 | ~2h | 3 tasks | 27 files |
| Phase 02 P14 | 40min | 3 tasks | 26 files |
| Phase 02 P28 | 90min | 3 tasks | 13 files |
| Phase 02 P13 | resumed after interruption | 3 tasks | 30 files |
| Phase 02 P16 | one session | 3 tasks | 26 files |
| Phase 02 P20 | single session | 3 tasks | 25 files |
| Phase 02 P22 | single session | 3 tasks | 26 files |
| Phase 02 P21 | single session | 3 tasks | 24 files |
| Phase 02 P25 | single session | 3 tasks | 14 files |
| Phase 03 P01 | 45min | 3 tasks | 22 files |
| Phase 03 P02 | 35min | 3 tasks | 9 files |
| Phase 03 P03 | 11min (closeout) | 3 tasks | 12 files |
| Phase 03 P04 | 25min | 3 tasks | 17 files |
| Phase 03 P05 | 75min | 3 tasks | 11 files |
| Phase 03 P07 | 25min | 3 tasks | 7 files |
| Phase 03 P08 | 50min | 3 tasks | 6 files |
| Phase 03 P06 | 35min | 2 tasks | 4 files |
| Phase 03 P09 | 70min | 3 tasks | 9 files |
| Phase 03 P10 | 45min | 3 tasks | 5 files |
| Phase 03 P11 | 35min | 2 tasks | 3 files |
| Phase 03 P15 | 15min | 2 tasks | 2 files |
| Phase 03 P12 | 90min | 3 tasks | 23 files |
| Phase 03 P13 | 50m | 3 tasks | 12 files |
| Phase 03 P21 | 1h30m | 3 tasks | 17 files |
| Phase 03 P22 | ~1h30m | 3 tasks | 11 files |
| Phase 03 P17 | 90min | 3 tasks | 11 files |
| Phase 03 P18 | resumed after interruption | 3 tasks | 11 files |
| Phase 03 P20 | ~1h | 3 tasks | 18 files |
| Phase 03 P23 | 12min | 3 tasks | 10 files |
| Phase 03 P24 | ~75min | 3 tasks | 19 files |
| Phase 03 P31 | ~1h | 3 tasks | 20 files |
| Phase 03 P28 | resumed after interruption | 2 tasks | 5 files |
| Phase 03 P29 | ~5h (4 gate attempts) | 2 tasks | 9 files |
| Phase 04 P03 | 15min | 2 tasks | 10 files |
| Phase 4 P04 | 25min | - tasks | - files |
| Phase 4 P05 | 20min | 2 tasks | 10 files |
| Phase 04 P06 | 40min | - tasks | - files |
| Phase 4 P23 | 10min | - tasks | - files |
| Phase 04 P07 | 25min | - tasks | - files |
| Phase 4 P08 | 25min | 2 tasks | 3 files |
| Phase 04 P09 | 25min | - tasks | - files |
| Phase 04 P10 | 55min | - tasks | - files |
| Phase 4 P11 | ~2h | - tasks | - files |
| Phase 04 P12 | 2h | - tasks | - files |
| Phase 04 P13 | 90m | - tasks | - files |
| Phase 4 P04-15 | 45min | - tasks | - files |
| Phase 4 P04-14 | ~2h | - tasks | - files |
| Phase 4 P16 | 70min | - tasks | - files |
| Phase 04 P17 | 60min | - tasks | - files |
| Phase 04 P18 | ~2h | 3 tasks | 21 files |
| Phase 04 P19 | resumed | - tasks | - files |
| Phase 4 P20 | one session | - tasks | - files |
| Phase 4 P04-21 | 40min | - tasks | - files |
| Phase 04 P24 | 25min | - tasks | - files |
| Phase 04 P22 | 75min | - tasks | - files |
| Phase 4 P25 | 40min | - tasks | - files |
| Phase 4 P26 | 75min | - tasks | - files |
| Phase 4 P04-33 | 50 min | - tasks | - files |
| Phase 04 P27 | 25min | - tasks | - files |
| Phase 04 P28 | ~1h | 2 tasks | 19 files |
| Phase 04 P29 | ~1h30 | 2 tasks | 26 files |
| Phase 04 P30 | 1h30 | 3 tasks | 22 files |
| Phase 04 P31 | ~1h15 | 2 tasks | 14 files |
| Phase 04 P32 | 45min | 2 tasks | 17 files |
| Phase 4 P34 | ~2h | 2 tasks | 7 files |
| Phase 05 P01 | 45min | 3 tasks | 8 files |
| Phase 05 P02 | 50min | 3 tasks | 17 files |
| Phase 05 P03 | 40min | 3 tasks | 8 files |
| Phase 5 P04 | 1h45m | 3 tasks | 17 files |
| Phase 5 P05 | ~3h | 3 tasks | 22 files |
| Phase 5 P6 | ~1h | 2 tasks | 6 files |
| Phase 05 P07 | 1h45m | 3 tasks | 18 files |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table. The full contradiction register (R-01..R-52) is in `.planning/research/SUMMARY.md` and is committed as `.planning/DECISIONS.md` in Phase 1.
Recent decisions affecting current work:

- [User, 2026-10-05]: Go Gin builds only its own routes (auth, user, tenant, system, search bots, MCP, CLI). Python owns all RAG/ML pipelines. Go mirror engines are v2 (recorded deviation from docs).
- [User, 2026-10-05]: Billing (BILL-01..10 from `docs/apis.md`) is in v1 scope (Phase 8).
- [User, 2026-10-05]: Doc stores in v1 are Elasticsearch (default) and Infinity. All others are v2.
- [Roadmap]: Thin real vertical slice first. Phases 2 to 5 reach the Core Value before any breadth; Phase 5 is a hard gate for Phases 6, 7 and 8.
- [Roadmap]: `DocStoreConnection` port and the Elasticsearch adapter land in Phase 3 (not Phase 4) so dataset creation is verified against a real index.
- [Phase 01]: Plan 01-01: only R-03/R-17/R-18/R-48 user-confirmed; register R-01..R-73 in DECISIONS.md
- [Phase 01]: 01-03: pickle gate rejects Unpickler subclasses; gate-ok honoured only in test trees; secrets gate skips docs/, scripts/ci/, .planning/
- [Phase 01]: 01-05: Go exact-only under /api/v1/system/ (R-53); Python catch-alls /api/ and /v1/
- [Phase 01]: 01-11: Go --migrate is verify-only; VerifySchema over SchemaProvider (SELECT-only), type families, scratch DB for drift tests
- [Phase 02]: [02-12] Auth guard decides from stored token plus fetched user; token store is subscribable so a purge re-renders the guard; / registry entry is auth:required
- [Phase 02]: R-117 Python gate details: 5 s lookup timeout, fail-closed 503 on any resolver error, beta rows also accept access and API tokens, resolver seam keyword-only, static_folder=None
- [Phase 02]: [02-16] R-120: avatar re-encoded on a 256x256 canvas, confirmation field on password change, server Dark theme only without a local choice
- [Phase 02]: Plan 02-20 (R-121): API token management is owner-session only; cap 50 and 20 creations/hour per tenant; exact BINARY matching; token principals never superuser; route-template request log
- [Phase 02]: R-123: permission matrix keyed (area, action); invite never membership; one 404 for invisible tenants; owner-only invite rate limited
- [Phase 02]: R-124: API tokens page - tokens.action.* labels, owner-only forbidden state and home card, own 409/429/403 messages, aria-disabled pending, caption focus after delete
- [Phase 02]: R-127: matrix rows generated from routes.yaml with a fixture guard; Nginx access log masks token paths and drops query and Referer; Go and Python loggers mask credential spellings
- [Phase 02]: R-128: gate stack runs the mail profile and exports SERVICE_CONF and MYSQL_ROOT_PASSWORD for host-run tiers; TEN-01, TEN-05, UI-42 left partial (B-18, B-22)
- [Phase 03]: [03-01] Dev override uses DEV_LLM_ALLOW_PRIVATE_BASE_URLS (default true) so the example's false never shadows it; llm encryption key is URL-safe base64 of 32 bytes validated lazily; provider-test limit 10 per 300 s per tenant
- [Phase 03]: [03-02] Nginx key-shape map entry keeps the prefix and drops the key and the rest of the URI; url_guard judges every IP spelling after resolution and always denies link-local, metadata and project service hosts; DNS-rebinding window accepted (T-03-02-02)
- [Phase 03-03]: Workspace selector persists {userId, tenantId} in localStorage devrag.workspace, validated against server memberships; radio menu items hand-written on installed Radix (D-21)
- [Phase 03]: 03-04: gen_routes lets a registry row tighten an api/beta family to jwt (key-writing methods share a path with readable ones)
- [Phase 03]: 03-04: dataset_visible requires workspace membership even for the creator; me datasets have no owner/admin override
- [Phase 03]: 03-05: 402 maps to ERROR_INVALID_REQUEST (provider_status kept); extra_headers dropped unless trust_extra_headers; per-call no-redirect httpx client with captured error body; pytest ignores two third-party pydantic warnings from litellm
- [Phase 03]: 03-07: StorageNotFound added as StorageError subclass; unknown storage.impl raises ConfigError; presigned URLs implemented but not routed in Phase 3 — callers must tell absent objects from failures; matches the settings loader; URL carries internal MinIO endpoint
- [Phase 03]: 03-08: one shared index ragflow_{tenant_id}; search hits carry id and _score; insert refuses a missing index so the engine never auto-creates it unmapped
- [Phase 03]: 03-06: embedding token limit is min(8191, model_meta.max_tokens) for all providers; target validation (incl. Ollama /v1) surfaces as ERROR_INVALID_REQUEST on the first encode(), not in the constructor — uniform input bound; construction stays I/O-free
- [Phase 03]: Composite model ids are bounded at 128 characters in total; save_instance/add_models refuse longer ones with models_invalid (03-09)
- [Phase 03]: save_instance stores api_base/api_version exactly as given; Change key must resend the stored address (03-09)
- [Phase 03]: Existing models keep max_tokens on re-save; embedding models require a recorded dimension (03-09)
- [Phase 03]: 03-10: one limiter hit per provider save or add; address equality treats no address and the documented default as equal; tests overriding Settings must rename service hosts so the fake provider is not on the deny list
- [Phase 03]: LLMBundle usage log fields are usage_in/usage_out/usage_total because the log redactor masks any field name containing 'token'; bundle_error mirrors provider_service._failure; a failed counter write is logged and the answer still returned — 03-11
- [Phase 03]: 03-15: PDF magic strict at offset 0; extension must be on allow-list and in ALLOWED_MIME_BY_EXT; magic mismatch is unsupported_type; auto_rename_batch added
- [Phase 03]: 03-16: upload authorises the dataset before reading the body; CappedRequest counts streamed bytes against max_file_bytes + 1 MiB (Quart's per-request max_content_length only guards the parser); body_timeout set per request on the upload route only; dedupe reuses a blob only after a byte comparison; parser override is query-only and merged over the dataset config; new reasons parser_invalid, storage_unavailable, forbidden
- [Phase 03]: 03-17: delete locks the file rows (sorted) before deleting links and counts remaining links with a locking read; documents are re-locked by primary key inside the dataset lock so a racing delete is the one 404; can_remove_document gets the permission subject so API tokens are not elevated to the owner role; ids shape errors are ids_invalid, list query errors query_invalid
- [Phase 03]: 03-18: dataset delete removes the dataset's rows from the shared tenant index and never drops it (R-136); update runs in the docstore executor; delete_datasets returns the deleted ids (not a count) and a part-way failure carries data.deleted; embd_id changes only while doc_num and chunk_num are 0, re-read under kb-upload
- [Phase 03]: 03-19: the isolation table is registry-driven (INVOKERS plus a unit guard); rows whose registry roles admit normal but whose object rule refuses a member for A's resource are listed in NORMAL_IS_REFUSED_ON_A_RESOURCE; a token created by a member is pinned to the member's own workspace; the Python request log records a matched route as its template and an unmatched path through the redactor; no product defect found
- [Phase 03]: 03-27: live_model tier runs against the real OpenRouter (llama-3.1-8b-instruct, bge-m3 at 1024 dims, 4 chat-class and 2 embedding calls per run); missing key fails the fixture and the preflight; bad key is 400 provider_refused with the session kept; gc_at_loop_teardown lives in test/conftest.py
- [Phase 03]: 03-12: GET /providers/{provider}/instances/{instance} tightened to auth jwt (shows last4 and address; no token subject holds update_llm_keys) — Keeps the cross-tenant matrix rule (jwt row, API token, 401) and avoids a dead 403 for tokens
- [Phase 03]: 03-12: secretbox.seal drops base64 padding; envelopes whose payload needed padding could not be opened — Regression fix with a test for key lengths 0..69; affects every real provider key not of length 2 mod 3
- [Phase 03]: 03-12: handlers read settings on the loop and run blocking work via run_blocking(named executor, timeout); credentials_visible decides address and last4 by subject (owner, admin) — Worker threads have no app context; a token inherits the owner's role but not its subject
- [Phase 03]: 03-13: PATCH /models/default body puts no length bound on model ids, so an over-long id is a typed 400 model_unavailable from the service, not a generic validation error — Plan requires model_unavailable; Nginx 1m body limit caps size and parse_model_ref checks length first
- [Phase 03]: 03-13: absent key leaves a default slot alone (model_fields_set), null clears it, a refused slot in a two-slot body writes nothing — T-03-13-05: unset vs null must never clear a default by accident; set_defaults verifies both before one UPDATE

- [Phase 03]: 03-20: provider names are literals except OpenAI-compatible (key models.provider.compatible.name); no defaults card or placeholder until 03-22; model data keys on [ws, tenantId, ...] and the role comes from useActiveWorkspace; UI-37 stays pending until 03-21 and 03-22
- [Phase 03]: 03-28: Phase 3 decisions are rows R-136..R-152 in DECISIONS.md (all accepted, auto); CLAUDE.md pins litellm 1.103.2; B-09 closed; B-31..B-33 opened; unit test pins the records and the pin
- [Phase 03]: 03-21: a provider call is classified by HTTP status plus data.reason (only 400 provider_refused carries server text, <=300 chars); a refusal is inline and never a session event; Change key and Change address send one registered model from the provider view; dialog content is unmounted on close so the typed key, request and mutation are dropped; UI-37 now waits only on 03-22 (defaults card)
- [Phase 03]: 03-22: defaults are an explicit choice (initial value only from a saved default whose model still exists, nothing preselected); the defaults card loads and fails independently of the providers card; members get a read-only definition list; the live Models journey uses the real OpenRouter key in the browser tier on the orchestrator's instruction (no Node fake provider, so T-03-22-04 is accepted with output scans); UI-37 complete
- [Phase 03]: 03-24: the "Stop uploading?" confirmation is built on the Dialog primitive with role=alertdialog because ui/alert-dialog.tsx resolves a second copy of Radix focus-scope and dismissable-layer (react-dialog 1.2.0 nested under alert-dialog) and cannot layer over the upload Dialog; do not stack AlertDialog over Dialog. Uploads are one POST per file with timeout 0, two in flight; a real 401 only stops the queue; UI-12 stays Pending until 03-31 mounts the dialog
- [Phase 03]: 03-30: the datasets gallery and create dialog place a failed create by HTTP status plus data.reason in pages/datasets/errors.ts (duplicate_name under Name, model_unavailable and dimension_unsupported under Embedding model, no_default_embedding as the blocked form, everything else an alert; server text only in an alert, <=160 chars); the form-or-blocked choice is made once when defaults and models first arrive; a saved default whose model is gone counts as no default; Radix modal dialogs need onCloseAutoFocus from the owner because there is no DialogTrigger; the gallery error heading is the full-sentence key datasets.error.loadList because a locale value "datasets" collides with the no-hardcoded-copy scan
- [Phase 03]: 03-25: dataset settings and delete are controlled dialogs with no trigger (owner passes onCloseAutoFocus and onSuccess); the card shows the actions menu only when canManageDataset (creator, workspace owner, admin) and owns both dialogs; the menu is non-modal so a dialog opened from it leaves no pointer-events lock; the delete dataset dialog never enables confirm from a cached count and stops fetching the detail once Delete is pressed; document-delete copy lives under datasets.documentDelete.* because the locale value of datasets.card.documents_* makes the no-hardcoded-copy scan reject any source string starting with documents. (03-31 will meet the same collision for documents.*)
- [Phase 03]: 03-31: the dataset workspace page binds the workspace by ref (boundTenantRef is written before the store switch; the leave-for-/datasets effect reads the store and compares it with the ref, so a deep link into a joined workspace stays and only a user switch navigates); a deep-link switch goes through the store's bindActive/bound flag so the header selector announces it; the sidebar marks Datasets on /dataset/ paths through Link plus isNavActive (NavLink cannot); document-table copy is under datasets.files.* (documents.* collides with the copy scan); UI-11 and UI-12 complete
- [Phase 03]: 03-26: the browser tiers never see the real provider key (Node fake provider for vitest, Python fake_provider_stack for Chrome; 0 real provider calls); real-Chrome presses are real mouse events that wait for document.getAnimations() to settle and run in a 1280x900 metrics override (headless default viewport put dialog buttons off-screen); the throttled 12 MiB upload (1 MiB/s, >10 s) proves the upload call's timeout 0; the window drop guard could not be confirmed in headless Chrome (an unguarded page does not navigate on a CDP drop) and stays jsdom-only; SECRET_BULLETS renamed MASK_BULLETS so the secrets gate stays 7/7
- [Phase 03]: 03-29: the phase exit gate (`scripts/clean_room.sh --runs 3`, port 8088, key present, `live-model` included) passed three consecutive runs on attempt 4 (746, 782, 762 s); the Go cross-tenant matrix covers owner-go rows only (R-153, Python matrix is the superset); tamper tests flip a fully significant base64 character; a provider ERROR_TIMEOUT on the first gate attempt was transient and nothing was loosened
- [Phase 04]: Phase 4 Plan 03: too_many_chunks is a terminal failure code (R-157)
- [Phase 04]: 04-10: start refuses in a fixed order across all ids, re-checks not-running under the dataset lock before pruning the index; cancel settles totals only for cancelled documents
- [Phase 4]: 04-11: run_pipeline is synchronous and leaves task_limiter and mark_task_done/failure-line persistence to the 04-12 executor; PLAIN_MESSAGES lives in common/ingest_codes.py
- [Phase ?]: 04-12: user cancel keeps indexed chunks; lock released before republish; roll-up reads latest [pages]/[skipped] per task
- [Phase ?]: 04-13: task-executor scaled copies share one image, no names; Valkey volatile-lru (R-157)
- [Phase ?]: 04-14: cancel is not rate limited; only parse start spends a parse_rate ticket; limiter outage answers queue_unavailable (fail closed)
- [Phase 4]: 04-16: chunking values typed open in PATCH body so bad values are typed parser_config_invalid; page-count storage failure degrades to one full-range task (R-172)
- [Phase ?]: R-173: batch-update-status answers {updated, enabled}; stored switch reverted on index failure; run-log rows deleted with documents
- [Phase 04]: R-174/R-175: chunk API shapes; embed first, one update_by_query, late embedding dropped after 40 s
- [Phase ?]: R-176: ingestion read surface uses result key, plain errors, 409 model_unavailable
- [Phase ?]: R-177: page images JPEG zoom 3 with content-hash ETag, 2-thread PDF executor, bounded temp PDF cache, inline only for PDF/PNG/JPEG, HTML never text/html
- [Phase ?]: R-178: SPA reads chunk_count with chunk_num fallback; confirmCountsOf in document-service.ts
- [Phase ?]: R-179: executor re-settles totals when a task stops on a cancel; test containers located by label
- [Phase ?]: R-180: ApiError.kind for timeouts, usePollHealth via query timestamps, onSettled refresh (plan 04-25)
- [Phase ?]: R-181: inSearch key names, router above the table, error state only before first load, files.ts area
- [Phase ?]: R-182: live PDF chunk_token_num = 3 x longest line + 4 gives 26 chunks; 57 chunks embedded of 72 cap
- [Phase 04]: R-183: DatasetFiles owns the details sheet; Parse again fires after the sheet unmounted; failure messages keep 301 chars
- [Phase 04-29]: R-184: raw zod resolver with a second parse on submit; mode literals in SETTINGS_MODES; method title 'Tables'; Save clickable when dirty but invalid — Resolver cannot type transformed output; copy scan collisions; range messages must be reachable
- [Phase 04]: R-185: chunk inspector requests binding, then document detail, then the chunk list; boxes are percent of the page clipped to it; usePageImage is the only object-URL site
- [Phase 04]: R-186: chunk editor keeps an Editing snapshot; blocker only on pathname or id/doc; leaving actions guarded as actions — typed text must survive a 404 refetch and the list's own page step
- [Phase 04]: R-187: useBlobUrl is the single object-URL site; downloads re-typed as octet-stream; text previews are pre text nodes capped at 262144 characters — plan 04-32
- [Phase 05]: 05-01: R-192..R-202 recorded; R-26 closed (SSE framing), R-27 refined (0-based marker index); fake provider gains gated chat stream, request record, TEI/OpenRouter rerank; strict xfail must_not case awaits 05-03
- [Phase 05]: 05-02: R-203 retrieval settings and synonyms; fuse uses the vector share (1-w)*term + w*vector; synonym cache fails open to the in-repo dictionary; compose passes RETRIEVAL_* to the app
- [Phase 05]: R-204: must_not rides inside condition; two-stage search (pool top_k, kNN-only stage 2 to cosine); RETR-09 and RETR-13 Partial
- [Phase 5]: R-205: retrieval-test body bounds, embedding_mismatch, rate key retrieval:{tenant}:{user}, 45 s handler; rate guard runs before dataset authorisation; RETR-16 Partial
- [Phase 5]: R-206/R-207: rerank is model type bit 16 with a rerank_id slot; TEI is a keyless rerank-only sixth provider (default http://tei:80 skips the SSRF guard by exact match); OpenRouter rerank exists (D-02); rerank_id on the retrieval route fails closed (502 rerank_unavailable, 409 model_unavailable); LLM-09 Partial
- [Phase 5]: R-208: similarity threshold 0.2 kept; measured on real bge-m3, relevant 0.2867..0.6381, irrelevant 0.0783..0.1221, planted-fact wording 0.6796..0.7979; probe is manual (scripts/probe), 19 of 24 query embeddings, no chat call
- [Phase 05]: R-209: assistant rules as built (D-10 binding, per-reader chat-time set, keep-hidden save, D-23 count, D-24 manage matrix, D-26 cascade); deleted dataset ids are dropped by the next save that sends kb_ids
- [Phase 05]: R-210: assistant view keys explicit; icon is a PNG or JPEG data URL up to 400,000 chars, detail only; plan 05-08 must carry data.reason dataset_not_found on its 404
- [Phase 05]: R-214: chat turn preparation precedes provider work; empty retrieval skips the chat model; completion persistence and async usage writes run through named executors.
- [Phase 05]: R-215: SSE deltas and final frame run through Nginx; a stopped turn stores the canonical partial answer, cited subset and estimated usage, and the provider read deadline settles a held stream before Quart cuts it.
- [Phase 05]: R-216: the live 8B chat model cited the planted chunk in all 15 probe turns with no raw no-marker answers, so the D-05 switch rule kept the configured default.

### Pending Todos

None yet.

### Blockers/Concerns

Current session (2026-10-27): final timing is complete and B-37/B-39/B-40 are resolved. Core review found and fixed owner lease renewal, nonstream finalization timeout and ingestion roll-up switch races, with failing regressions first. The full current unit suite passes 2411 tests (six existing skips), and the full current integration suite passes 905 tests. The rebuilt app/worker use cap 16 and the fixes. Ordinary E2E is rerunning alone in 05-E2E-FINAL.log after an earlier 867-pass run exposed a stale absent-TEI test, the roll-up race and a concurrent-fixture cleanup deadlock. Serial E2E will run alone afterward, then only the 17 outstanding live-model and live-ingestion checks. Paid Phase 5 API/browser result 14/14 is retained and must not be repeated. The final R-231, summaries 15/28 and validation sign-off remain pending gate completion. No commits or requirement checkbox changes; Phase 4 B-36 stays deferred.

Host blockers (measured 2026-10-05). Items marked USER ACTION cannot be fixed by agents.

- [Phase 1] Disk: about 6 GB free (97% used); the stack needs tens of GB for images, volumes and models. USER ACTION: free space before Phase 1 execution. Pruning Docker data needs consent.
- [Phase 1] `vm.max_map_count` is 65530; Elasticsearch needs 262144 or higher. USER ACTION: `sudo sysctl -w vm.max_map_count=262144` and persist it.
- [Phase 1] RAM: about 5 GB free of 15 GB; docs assume 8 GB per engine container. Mitigation: dev compose override (ES heap 1 GB, reduced MySQL buffer pool, one worker). User may need to close other workloads.
- [Phase 3] No LLM API key and no Ollama: a real chat model and a real embedding model are required from Phase 3 onward, or the Core Value cannot be verified. USER ACTION: supply an OpenAI-compatible key or approve Ollama in the dev compose (adds several GB of disk).
- [Phase 5, 6] No GPU: CPU-only `onnxruntime`; rerank over 1024 candidates and OCR of long scans are slow. The `gpu` profile (DEPLOY-06) can be built but not verified on this host; record in BLOCKERS.md.

Other concerns:

- [Phase 1] 16 register rows still need user sign-off (R-02, 04, 06, 09, 11, 21, 24, 26, 38, 39, 41, 42, 44, 49, 50, 51); R-03, R-17, R-18 and R-48 are user-confirmed. Mode is yolo, so unresolved rows take the proposed resolution and are recorded as such in DECISIONS.md.
- [Phase 1] `docs/apikey llm.md` is unread (possible credential material). Do not open, commit or rely on it until the user reviews it; never run `git add docs/` wholesale.
- [Phase 1] Project path contains a space and `@`: quote every path and set the compose project `name:` explicitly.
- [Phase 6] DeepDoc ONNX model acquisition, licence and CPU throughput are unverified; highest research risk.
- [Phase 8] ING-20 (NATS JetStream) and DEPLOY-09 (`ragflow-go` profile with NATS) are still v1; confirm with the user or move to v2 before Phase 8 is planned. (IDX-11..13, DEPLOY-05, SYS-08 already moved to v2.)
- [Phase 8] Phase 8 holds 117 requirements across about ten subsystems; consider splitting it when it is planned.
- [Phase 7, 8] Verification needing third-party credentials (Stripe test key, chat-channel bot accounts, OAuth providers, paid search tools) will be "complete with blocker" unless the user supplies them.

## Deferred Items

Items acknowledged and carried forward from previous milestone close:

| Category | Item | Status | Deferred At |
|----------|------|--------|-------------|
| *(none)* | | | |

## Session Continuity

Last session: 2026-12-20
Stopped at: Real OpenRouter vision, enrichment, résumé, RAPTOR and cited-answer checks passed. The approved OpenDataLoader 2.6.0 offline conversion and separate Chrome-to-index replay passed. Cloud provider endpoints remain missing. The separate live packet is approved and its retained ledger is current; the approved vision cap is exhausted.
Resume file: .planning/phases/06-deep-parsing-and-chunking-breadth/06-29-CHECKPOINT.md

2026-10-27 full-access resume: B-39/B-40 conditions no longer reproduce. Project guard confirms existing containers belong to this checkout; all devrag services are healthy. Approved BGE model/revision, AVX2, 3 GiB and cpuset 0,2,4,6 verified. Final row runs in durable 05-RERANK-RECOVERY.log with 05-RERANK-BGE-RECOVERY.samples.json per repetition. Full unit suite runs separately on cores 8–15 in 05-UNIT-RECOVERY.log. No paid inference repeated.

2026-10-27 active continuation: first ordinary E2E completed 867 passed, two failed, one cleanup deadlock (1090.48 s). Corrected the stale absent-TEI test (focused rerun green). Fixed chat lease stage renewal and bounded nonstream finalization after failing regressions; 59 affected integrations green. Fixed the roll-up switch race (current status under row lock, checked index update before completion); all 51 affected integrations green. Updated R-163/R-212/R-215. App and worker rebuilt with these fixes. Full integration tier now running sequentially in 05-INTEGRATION-FINAL.log; unit tier running in 05-UNIT-FINAL.log. Final BGE row has four durable repetitions; fifth running, then script measures cached restart and merges provenance. Next: finish report/cap/memory and 05-15 summary, ordinary E2E full rerun after integration ends, serial E2E alone, outstanding 17 live checks once, final records/review/validation and 05-28 summary. Do not repeat successful paid Phase 5 14 checks. Do not commit or claim Phase 4 B-36.

Timing completion: 05-RERANK-TIMING.md and merged samples now contain all 12 rows / 60 raw repetitions with source hashes and final-row recovery provenance. Peak sizing 2267.136 MiB -> 3072m (3g), cap 16, cached restart 9.954 s. Review report 05-REVIEW.md records three resolved correctness findings and one resolved stale test. Final full unit result 2411 passed / 6 existing skips (104.50 s); 05-INTEGRATION-FINAL.log currently running 905 selected integration tests. Next run full ordinary E2E alone after integration, then serial E2E alone, then only test_live_models.py + test_live_ingestion.py (17 live checks). Preserve already-passed Phase 5 paid checks, no commits, no B-36 claim.

Latest continuation: full fresh integration completed 905 passed / 3381 deselected in 877.07 s, including real BGE and all new regressions. Full ordinary E2E rerun is active (05-E2E-FINAL.log), then serial E2E and only the remaining Phase 3/4 live files. Timing is complete. No paid Phase 5 rerun or commit.

2026-10-27 final continuation: plans 05-15/05-28 summarized, all automated gate tiers green and R-231 pinned. See 05-GATE-LOG.md, 05-VERIFICATION.md and 05-HUMAN-UAT.md. Paid Phase 5 checks were preserved; only outstanding Phase 3/4 live checks ran once. Final phase status human_needed; no automatic Phase 6 transition.

2026-10-27 Phase6 planning/admission handoff: user invoked plan-phase6 --auto, then resume. No Phase5 UAT answer was recorded. Phase6 research/UI/source/validation contracts and30 plans pass inline checks; auto entry completed audit preparation only. Pending blocking-human package/model/budget acceptance is in06-APPROVAL.json; no response is inferred from resume. Continue at06-CHECKPOINT.md Task2. No commit/staging/requirements edits.

2026-10-27 user authorization update: "push t github too" authorizes staging, committing and pushing reviewed completed work to the configured GitHub remote (6sLOGAN78/devRAG,master). Earlier no-commit/no-staging notes are historical and superseded for this work. Preserve local credentials/model caches and scratch; no force push or requirement-checkbox changes. Continue Phase6plan03 after publishing completed01/02 and Phase5work.

2026-11-18 resume: Session resumed via gsd-resume-work. Plan06-27 partially implemented in working tree (ocr=64 capability bit, ocr default slot, API/OpenAPI/defaults-card, locale files, 3/3 focused unit). User chose "build now, live later": complete the06-27 slice with deterministic test-only providers and zero external/paid calls; real PaddleOCR/Mistral live evidence stays pending until the user supplies credentials and an approved probe budget. The9/8 parser budget deviation still forbids further external parser submits. Proceeding to /gsd-execute-phase 6 (plan27).

2026-11-18 plan 06-27 outcome: PaddleOCR/Mistral OCR slice built (ocr bit 64 default slot, OCR-only providers, worker-side tenant-key drivers, probes, pipeline routing, UI selectors, regenerated OpenAPI/TS). Unit 2,853 passed, frontend 2,206 passed, tsc/vite build clean, CI 7/7, R-258 appended. Integration and e2e files are written but NOT run: the Docker host has 0 images/containers/volumes, so there was no stack. See 06-27-CHECKPOINT.md; no SUMMARY. Live PaddleOCR/Mistral gate OPEN pending user credentials and approved probe budget; zero external calls, 9/8 parser budget unchanged. Nothing staged or committed.

2026-11-19 continuation: Docker host had been wiped (0 images/containers/volumes, /var/lib/docker recreated 2026-11-17 21:28); user confirmed data loss and approved rebuilding core + DeepDoc from pinned/approved sources (make up, make deepdoc-up; BGE reranker, MinerU and Docling NOT restored). After a host reboot the four infra containers were restarted (volumes intact). Plan06-27 real-stack runs found and fixed two test-harness bugs (make_settings() draws a fresh random key store per call; fake provider before_request drained multipart bodies) and one product bug (rag/svr/progress.py ledger regex dropped mistral/paddleocr backends; RED/GREEN unit regression added). Results: plan27 integration 12/12, e2e (not live_model) 4/4, full unit 2,856 passed/8 skips, CI 7/7. Full integration tier running into 06-27-INTEGRATION.log. Next: R-258 wording + records test, 06-27-SUMMARY.md. Live PaddleOCR/Mistral gate stays OPEN; 9/8 parser budget unchanged; zero external calls.

2026-11-19 plan27 complete (functional): 06-27-SUMMARY.md written; R-258 updated with real-stack evidence; B-41 (Docker data loss, partial rebuild) and B-42 (four stale integration tests + one flaky, all reproduced at HEAD) opened; ROADMAP Phase6 row 27/30 and Phase2 row corrected. Live PaddleOCR/Mistral gate open (06-30). Nothing staged or committed. Next: plan06-28 (needs Tencent LKEAP/SoMark credentials for its live part).
