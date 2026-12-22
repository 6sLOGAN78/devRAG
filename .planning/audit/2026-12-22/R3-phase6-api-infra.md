---
phase: 06-deep-parsing-and-chunking-breadth
reviewed: 2026-12-22T11:46:13Z
depth: deep
scope: "git diff 72a7c54 HEAD -- api common conf docker scripts internal cmd, plus uncommitted changes in api common conf docker scripts"
files_reviewed: 34
files_reviewed_list:
  - api/apps/restful_apis/dataset_artifact_api.py
  - api/apps/restful_apis/dataset_job_api.py
  - api/apps/restful_apis/dataset_tag_api.py
  - api/apps/restful_apis/document_asset_api.py
  - api/apps/restful_apis/document_metadata_api.py
  - api/apps/restful_apis/document_api.py
  - api/apps/restful_apis/dataset_api.py
  - api/apps/restful_apis/parse_api.py
  - api/apps/restful_apis/models_api.py
  - api/apps/restful_apis/provider_api.py
  - api/apps/route_policy_gen.py
  - api/db/migrations/0004_document_assets.py
  - api/db/migrations/0005_document_metadata.py
  - api/db/migrations/0006_dataset_jobs.py
  - api/db/migrations/0007_dataset_alteration.py
  - api/db/models/knowledge.py
  - api/db/services/dataset_artifact_service.py
  - api/db/services/dataset_job_service.py
  - api/db/services/dataset_tag_service.py
  - api/db/services/document_asset_service.py
  - api/db/services/document_metadata_service.py
  - api/db/services/document_service.py
  - api/db/services/knowledgebase_service.py
  - api/db/services/chunk_service.py
  - api/db/services/raptor_visibility.py
  - api/db/services/llm_service.py
  - api/db/services/provider_service.py
  - api/db/services/tenant_model_service.py
  - api/db/services/parser_config.py
  - common/settings.py
  - conf/routes.yaml
  - docker/docker-compose.yml
  - docker/docker-compose.dev.yml
  - docker/compose.deepdoc-egress.yaml
findings:
  critical: 3
  warning: 5
  info: 4
  total: 12
status: issues_found
---

# R3: Phase 6 API, services, workers and infrastructure audit

**Reviewed:** 2026-12-22T11:46:13Z
**Depth:** deep. I traced calls from the new routes into the services, into the worker (`rag/svr/dataset_jobs.py`, `rag/svr/pipeline.py`, `rag/svr/executor_loop.py`) and into `rag/utils/es_conn.py`.
**Mode:** read-only. I did not edit source, run services or call any provider.

Note: `06-CONTEXT.md` does not exist in the phase directory. I used `06-20-PLAN.md`, `06-23-PLAN.md`, `06-30-REVIEW.md`, `conf/routes.yaml` and `CLAUDE.md` for context instead.

## Summary

Every new route is in `conf/routes.yaml` and the generated policy. Each has an invoker in `test/testcases/test_phase3_isolation.py` (lines 370-383), and the leak sweep covers `/api/v1/parser-backends`. Cross-tenant isolation holds: every read and write first goes through `load_visible_dataset`, which returns the same 404 for foreign and invisible datasets. Asset and artifact downloads check visibility again after storage I/O.

The defects are within a tenant and in data lifecycle:

1. The metadata batch edit has no per-document authorization.
2. Dataset jobs and RAPTOR deletion authorize by the inherited role, so API tokens get elevated rights. This breaks D-26.
3. RAPTOR summary rows are never cleaned up. They stay readable through the chunk list after their source documents are deleted.

Infrastructure changes are acceptable. Dev relaxations stay in `docker-compose.dev.yml`. Provider and PDF-backend tokens reach only the DeepDoc container, and `/api/v1/parser-backends` returns names only. I found no secrets in tracked evidence files: `06-27-INTEGRATION.log` holds only `sk-fake-*` values and is untracked.

## Critical Issues

### CR-01 (BLOCKER): Metadata batch edit lets any member overwrite metadata on documents they cannot otherwise modify

**File:** `api/db/services/document_metadata_service.py:262-265` (`batch_edit_metadata`)
**Issue:** The only authorization is `authorize_upload(principal, dataset_id)`, a dataset-level check. Every member subject passes it: `datasets.manage_document` allows owner, admin, normal and api_token. No document in the batch goes through `can_remove_document`. Every other per-document write requires that check: chunking change (`document_service.py:390`), status toggle (`document_service.py:449`), removal (`document_service.py:527`) and chunk writes (`chunk_service.py:133`).

Plan 06-20 calls for an "atomic authorized batch" and tests for an "unauthorized mixed batch". No such test exists. `grep` finds only the read-side "mixed private metadata" leak check in `test_response_leaks.py:581`.

**Failure scenario:** In a `team` dataset created by user A, member B (role `normal`) uploaded nothing. B sends `PATCH /api/v1/datasets/{id}/documents/metadatas` with `{"document_ids": [<A's doc>], "metadata": {...}, "mode": "replace"}`. The call returns 200. It replaces A's human-entered metadata in MySQL and in every indexed chunk (`meta_fields_list`). Metadata feeds retrieval filters and the document views. If B tries to toggle or re-chunk the same document, the server answers 403.

**Confidence:** High. Confirmed by reading code.
**Fix:** After loading `documents` inside the lock (line 267), apply the same per-document rule:

```python
for document in documents:
    if not can_remove_document(document.created_by, visible.dataset.created_by, principal.user_id, visible.scope.subject):
        raise ServiceError(Kind.FORBIDDEN, reasons.FORBIDDEN, "forbidden")
```

`Document.created_by` must be added to the `select` at line 267. Also add a matrix test in which a `normal` member submits a batch mixing their own document with another member's, and assert 403 with no change.

### CR-02 (BLOCKER): Dataset jobs and RAPTOR deletion use the inherited role, so API tokens act as workspace owner (D-26 violated)

**File:** `api/db/services/dataset_job_service.py:64-68` (`_owned`). Callers: `start_job` line 108, `cancel_job` line 185, `dataset_artifact_service.delete_derived_index` lines 111 and 116.
**Issue:** `_owned` calls `can_manage_dataset(created_by, user_id, visible.scope.role)` and never calls `allowed(...)`. `_principal_for_token` (`auth_service.py:122-129`) gives an API token its owner's role, `owner`. Because `scope.role` is used and not `scope.subject` (`api_token`), any API token counts as elevated. It can manage every `team` dataset in the workspace.

`knowledgebase_service._require_manage` (line 427-431) states the rule this breaks: "The permission subject decides, never an inherited role". `test_a_token_is_judged_as_its_user_not_elevated_to_the_workspace_role` (`test_phase3_isolation.py:758`) enforces that rule for dataset PUT and DELETE. It was not extended to the new management routes. `_owned` is the only place in `api/db/services` that reads `.scope.role` for an authorization decision.

**Failure scenario:** The workspace owner issues an API token for an integration. With it, the integration calls `POST /api/v1/datasets/{member_team_dataset}/jobs {"type":"raptor"}` or `{"type":"enrich"}` on a dataset another member created. It can also call `.../jobs/{id}/cancel`, or `DELETE /api/v1/datasets/{member_team_dataset}/raptor`, which wipes that member's derived index. All three succeed. Job start triggers paid LLM calls on the workspace's provider key: up to 256 chunks, multiple batches each, or a RAPTOR hierarchy of up to 64 summaries. The same token gets 403 on `PUT /api/v1/datasets/{id}`.

**Confidence:** High on the code path. I did not run it.
**Fix:** Replace the body of `_owned` with the shared rule:

```python
def _owned(principal, dataset_id):
    visible = load_visible_dataset(principal, dataset_id)
    _require_manage(visible, principal.user_id)   # subject-based, includes allowed(...)
    return visible
```

Extend the D-26 test to cover job start, job cancel and `DELETE /datasets/{id}/raptor`, using `w.a_tokens[1]` on a member's team dataset.

### CR-03 (BLOCKER): RAPTOR summary rows outlive their sources and stay readable through the chunk list

**Files:**
- `rag/svr/dataset_jobs.py:189` (summary rows are written with `doc_id = snapshot[0]`)
- `rag/svr/dataset_jobs.py:200-205` (insert happens before artifact publication)
- `api/db/services/document_service.py:532` and `:563-572` (deletion removes only `doc_id in wanted`)
- `api/db/services/chunk_service.py:186` (chunk list has no `origin_kwd` filter)

**Issue:** Every summary row of a RAPTOR generation is attached to the first snapshot document. The rows are removed in only three cases: explicit `DELETE /datasets/{id}/raptor`, dataset deletion, or deletion or re-parse of that first document. Rows remain in these cases:

- (a) A different source document is deleted. `_remove_rows` drops the RAPTOR `DocumentAsset` rows and cancels running RAPTOR jobs, but it leaves the summary text in Elasticsearch.
- (b) A newer generation completes. Chunk ids hash the job digest (`rag/advanced_rag/raptor.py:131`), so old rows are never overwritten and build up.
- (c) `persist_raptor_artifact` fails (`StorageError` or `ValueError`) after `store.insert` succeeded, or the job is cancelled after the insert.

`raptor_visibility.visible_summaries` keeps these rows out of retrieval and chat references. However, `list_chunks` queries `{"doc_id": [doc.id]}` with no origin filter. Every stale summary therefore appears, labelled `origin: "raptor"`, in the chunk list of the first snapshot document. It can also be edited there: `update_chunk` turns it into an `edited` row, which takes it out of the RAPTOR visibility gate altogether.

**Failure scenario:** Documents D1 and D2 are in a dataset and a RAPTOR job runs, with D1 as `snapshot[0]`. A user then deletes D2 because it contained confidential text. The summaries, which paraphrase D2, remain in the index. Anyone who can see the dataset finds them under `GET /api/v1/datasets/{id}/documents/D1/chunks`. The delete response claimed D2's content was gone. Repeated RAPTOR runs also inflate the index and the chunk count for D1 without bound.

**Confidence:** High. Confirmed by reading code.
**Fix:**
1. In `_remove_rows`, when RAPTOR jobs or assets exist for the dataset, also run `engine.delete({"origin_kwd": "raptor"}, index, dataset_id)`. This matches what `delete_derived_index` does.
2. In `run_raptor`, delete the inserted `rows` by id when publication fails. After a generation is published, delete earlier `raptor_job_id_kwd` rows.
3. In `list_chunks`, exclude `origin_kwd == "raptor"` with `must_not`, or pass those rows through `visible_summaries`. Refuse `update_chunk` and `switch` on RAPTOR rows.

## Warnings

### WR-01 (WARNING): Concurrent Phase 6 index writers can silently lose updates

**Files:**
- `rag/utils/es_conn.py:286-300` (`update` returns `not body.get("failures")` with `conflicts="proceed"`)
- `api/db/services/document_metadata_service.py:267-303`
- `api/db/services/dataset_tag_service.py:123-128`
- `api/db/services/knowledgebase_service.py:524-532`
- `rag/svr/dataset_jobs.py:47-75` and `:135-141`

**Issue:** Phase 6 depends on `DocStoreConnection.update(...)` returning False when a write fails. With `conflicts="proceed"`, a version conflict goes into `version_conflicts`, not `failures`. The call then returns True even though conflicted rows were skipped, and a zero-match update also returns True. Version conflicts can occur because the new mutators only fence parsing (`run == "1"`), not running dataset jobs:

- Metadata batch edit, tag deletion and PageRank change do not check for a `running` `DatasetJob`.
- The enrichment worker updates each chunk (`dataset_jobs.py:135`) and publishes metadata (`_publish_metadata`) without taking the dataset lock.
- `batch_edit_metadata` reads `meta_fields` without `FOR UPDATE` (line 267). It later writes `changed[doc_id]`, which was computed from that stale read (line 301).

**Failure scenarios:**
- (1) An enrich job with `auto_metadata` publishes `_generated` between the user's read at line 267 and write at line 301. The user's write erases the generated metadata, and the job reports success.
- (2) A PageRank change while an enrich job is updating the same chunks returns 200, but the conflicted chunks keep their old `pagerank_fea`.
- (3) `DELETE /tags` succeeds, then a running `auto_tags` job writes the deleted tag back.

**Confidence:** Medium-high. The ES `conflicts=proceed` behaviour is documented and the code paths are confirmed. I did not reproduce the race.
**Fix:**
- Make `es_conn.update` return False when `version_conflicts > 0`. Better, return a count so callers can compare it with the expected number of rows.
- Have metadata edit, tag delete and PageRank change refuse with 409 while a dataset job is `running`.
- Read the documents in `batch_edit_metadata` with `FOR UPDATE` inside the final transaction and recompute the merge there.

### WR-02 (WARNING): Index-then-database writes have no compensation, so partial failures leave the index and MySQL out of sync

**Files:**
- `api/db/services/knowledgebase_service.py:524-536` (PageRank)
- `api/db/services/document_metadata_service.py:283-303`
- `api/db/services/dataset_tag_service.py:123-136`
- `rag/svr/dataset_jobs.py:73-75`

**Issue:** Each of these paths rewrites Elasticsearch rows one by one, then commits MySQL, or for tags never touches MySQL. Each path can stop partway and return 503: on `_deadline` (30 s), on a single failed update, or on a failed transaction at the end (`!= 1` at line 301). Index rows already rewritten stay rewritten. Plan 06-20 asks to "report partial backend failure honestly", but the response is a generic 503 and nothing is reconciled afterwards.

**Failure scenario:** A 100-document metadata edit on a large dataset hits the 30 s deadline after 60 % of chunk rows are rewritten. The API returns 503 and MySQL keeps the old metadata. Retrieval filters now match the new values for some chunks of some documents, and the document list shows the old values.

**Confidence:** Medium.
**Fix:** Commit MySQL first, under the row lock, with a pending marker. Then update the index and clear the marker, and let a reconciler retry rows that are still marked. Alternatively, record the original values and restore them on failure. For tag deletion, return the partial `count` rather than a bare 503.

### WR-03 (WARNING): RAPTOR deletion rewrites completed and failed job history to "cancelled"

**File:** `api/db/services/dataset_artifact_service.py:119-123`. Same pattern at `api/db/services/document_service.py:566`.
**Issue:** `delete_derived_index` selects all RAPTOR jobs of the dataset, whatever their status, and sets `status="cancelled"` without `update_time` or `update_date`. `_view` then reports historical `done` and `failed` runs as `run: "2"` (cancelled), with their original `updated_at`.
**Failure scenario:** A manager deletes the RAPTOR index. The job history now says every earlier generation was cancelled by a member. That contradicts the alteration audit and the original outcomes, and support cannot tell what actually happened.
**Confidence:** High.
**Fix:** Cancel only `status == "running"` jobs and stamp them with `_stamp()`. To mark artifacts as superseded, rely on the existing `DocumentAsset` deletion; do not change past outcomes.

### WR-04 (WARNING): Operator-paid cloud PDF parsers are open to every tenant with no allowlist or budget

**Files:**
- `api/db/services/parser_config.py:22` and `:58-63` (any `PDF_BACKENDS` name is accepted)
- `common/settings.py:289-303`
- `rag/parsers/backend_registry.py:169-186`
- `docker/.env.example` (`PDF_BACKEND_TCADP_TOKEN`, `PDF_BACKEND_SOMARK_TOKEN`)

**Issue:** Once an operator sets the TCADP or SoMark URL and token, every member of every workspace can set `layout_recognize: "tcadp"` or `"somark"` on their datasets. Each parse is then billed to the operator's cloud account. The only throttle is `parse_rate_guard`, which counts parse requests per workspace, not pages or spend. `executor_loop` caps cloud tasks at one attempt, so there is no retry multiplication, but there is still no per-tenant entitlement or page budget. Separately, dataset job start has no rate limit at all, so a manager can cycle start and cancel repeatedly on the workspace key.
**Failure scenario:** In a multi-tenant deployment, a free-tier workspace uploads 10,000 pages and selects `somark`. The operator's SoMark bill grows with no per-tenant cap or visibility.
**Confidence:** Medium. It is by design that the operator enables these backends, but no cost control exists for them.
**Fix:**
- Add an operator allowlist of tenants (or a flag per tenant) for each cloud backend, and validate `layout_recognize` against it when the dataset or document is saved.
- Meter cloud pages per tenant against a configured cap.
- Apply `write_rate_guard` (or a job-specific limiter) to `start_job`.

### WR-05 (WARNING): Image documents send pixels to the workspace's default vision model unless the user opts out

**File:** `rag/svr/pipeline.py:167-175`. Default comes from `api/db/services/parser_config.py:44` (`picture_ocr_only: StrictBool = False`).
**Issue:** When `picture_ocr_only` is not set, every JPG or PNG upload is captioned through `image_model`, or else through the workspace default `vision` model. That is a paid call per image block. If neither is set, the parse fails with `model_unavailable` rather than falling back to the local OCR result. `office_image_model` got an explicit opt-in after `06-30-REVIEW.md` CR-01. Standalone pictures did not, so setting a workspace vision default turns on paid captioning for every dataset in the workspace.
**Failure scenario:** An admin sets a vision default only to use PDF figure captioning in one dataset. From then on, every image uploaded by any member to any dataset makes a paid vision call.
**Confidence:** Medium. This may be deliberate RAGFlow `picture` parity, but neither `DECISIONS.md` nor the phase plans record the decision.
**Fix:** Require an explicit `image_model` on the dataset or document for captioning, and do not fall back to the workspace default. Alternatively, default to OCR-only and treat captioning as opt-in. Either way, record the decision as required by CLAUDE.md "Documentation".

## Info

### IN-01: Every job start runs a cross-tenant reconcile on the request path

**File:** `api/db/services/dataset_job_service.py:118` and `:296-309`
`start_job` calls `reconcile_running_jobs()`. That scans up to 20 running jobs from all tenants, calls `load_child` on each pending task, and can mark them failed, all inside one user's 30 s request. It works correctly, but it couples one tenant's latency to another tenant's state. Move it to the worker's periodic reconciler.

### IN-02: Adding a capability to an existing model fails with a 500 when the legacy row is missing

**File:** `api/db/services/tenant_model_service.py:196`
`TenantLLM.get(...)` raises `DoesNotExist` when the `tenant_llm` row is absent, so the request returns an unstructured 500. Use `get_or_none` and raise `_conflict()`.

### IN-03: RAPTOR summaries ignore dataset PageRank

**File:** `rag/svr/dataset_jobs.py:189`
`manual_row(...)` is called without `pagerank=`, so summaries in a dataset with PageRank > 0 have no `pagerank_fea` until the next PageRank save. Pass `pagerank` from the dataset row.

### IN-04: The DeepDoc egress override grants unrestricted outbound network access

**File:** `docker/compose.deepdoc-egress.yaml:1-10`
The override attaches DeepDoc, which parses untrusted PDFs with native libraries, to a plain bridge network. That allows outbound traffic to any host, not only the configured TCADP or SoMark origins. Consider an egress proxy with a host allowlist. This is optional and operator-scoped, and it is not part of `docker-compose.yml` by default.

## Checked and not flagged

- **Route registration:** all 15 new Python routes plus `/api/v1/parser-backends` are in `routes.yaml`, `route_policy_gen.py`, nginx and the isolation invoker map. `auth: api` excludes beta tokens.
- **Cross-tenant access:** `read_asset`, `read_artifact`, `list_alterations`, `list_jobs`, `get_job`, `aggregate_tags` and `get_flattened_metadata` all authorize every dataset before any index read and check again afterwards. Ids are validated against fixed patterns before the database is queried.
- **Asset lifecycle:**
  - Persisting assets is fenced by the dataset lock and the document row lock.
  - Blobs are released on failure.
  - `release_rows` runs inside the deletion transaction.
  - `prune_obsolete` runs under the lock.
  - Dataset deletion clears jobs, tasks, alterations and RAPTOR assets.
- **Model drivers and outbound URLs:**
  - Vision and OCR drivers use the existing `allow_private`/`deny_hosts` guards.
  - ASR only accepts the configured DeepDoc URL.
  - Backend URLs come from operator configuration only and are validated for scheme and credentials (`common/settings.py:578-605`).
- **Compose:**
  - `DEV_EXECUTOR_MEM_LIMIT` and `LLM_ALLOW_PRIVATE_BASE_URLS` appear only in `docker-compose.dev.yml`.
  - Production compose passes backend tokens only to `deepdoc`.
  - `clean_room.sh` now requires `ALLOW_PAID_WEB_TESTS=1`.
- **Migrations:** 0004-0007 are idempotent. 0005 backfills before setting `NOT NULL`.

## Verdict

**Do not ship Phase 6 as-is.** Cross-tenant isolation is solid, but there are three blockers:

- CR-01: horizontal privilege escalation on metadata edits.
- CR-02: API-token elevation on paid job start and derived-index deletion, against D-26.
- CR-03: content from deleted documents persists in RAPTOR rows and is readable through the chunk list.

Each needs a code fix and a regression test in the isolation or matrix suite. WR-01 and WR-02 should be fixed before Phase 6 is marked verified, because they undermine the "checked index writes" claim in the 06-20 and 06-23 acceptance criteria.

---

_Reviewed: 2026-12-22T11:46:13Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: deep_
