# Roadmap: devRag

## Overview

devRag implements the complete RAG platform specified in `docs/`: a dual-stack backend (Go Gin for identity, tenant, system, search bots, MCP and CLI; Python Quart for every RAG/ML pipeline), a React SPA, and MySQL / Valkey / MinIO / Elasticsearch persistence. The roadmap first reconciles the contradictions in the docs into a committed decision register and installs guardrails alongside the infrastructure and the two-server skeleton. It then drives one thin, entirely real vertical slice (identity, model config and upload, ingestion, retrieval and chat) to the Core Value: a user uploads a document and gets a streamed, cited answer with no mocked stage. Only after that gate does it widen: deep parsing and the remaining chunkers, agents and workflows, and finally the Go surface, CLI, integrations, metered billing and production deployment.

Every phase ships its API and its UI together and is verified against the real running stack through Nginx. Security controls, tenant-isolation tests and contract tests land with the feature they cover, never as a closing phase.

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Reconciliation, Guardrails and Dual-Stack Foundation** - Decision register and CI guardrails committed; infrastructure, shared schema and both API servers healthy behind Nginx (completed 2026-10-06)
- [x] **Phase 2: Identity, Tenancy and Authorization** - Users register and log in through Go, the same token works on Python, tenants are isolated and roles enforced (28 of 28 plans done 2026-10-08; awaiting phase verification; TEN-01, TEN-05, UI-42 partial, see BLOCKERS B-18, B-22) (completed 2026-10-08)
- [x] **Phase 3: Models, Knowledge Bases and Upload** - Tenants configure a real model provider, create datasets backed by a real index, and upload documents to object storage (completed 2026-10-10)
- [x] **Phase 4: Ingestion Pipeline** - Uploaded documents are parsed, chunked, embedded and indexed by a reliable background worker with live progress (implemented 2026-10-19, verified 2026-12-12)
- [x] **Phase 5: Retrieval and Cited Chat (Core Value Gate)** - A question about an uploaded document yields a streamed, cited answer in the UI with no mocked stage
- [x] **Phase 6: Deep Parsing and Chunking Breadth** - Layout analysis, OCR, table recognition, every documented file type and chunker, LLM enrichment and RAPTOR
- [ ] **Phase 7: Agents and Workflows** - Users build, run and debug agent workflows on a canvas, with tools, sandboxed code and webhook triggers
- [ ] **Phase 8: Go Surface, CLI, Integrations, Billing and Production Deployment** - CLI, admin, search bots, MCP server, channels, connectors, metered billing, Infinity engine and the production image

## Phase Details

### Phase 1: Reconciliation, Guardrails and Dual-Stack Foundation

**Goal**: Every load-bearing doc contradiction is resolved in a decision register committed to the repo, guardrails against fakes and drift are enforced in CI, and a developer can bring up the infrastructure with both API servers answering through one ingress on one shared schema
**Mode:** mvp
**Depends on**: Nothing (first phase)
**Requirements**: DEPLOY-02..04, DEPLOY-11..16, DATA-01..06, DATA-08, API-01..13, SYS-01..07, UI-01, UI-03, SEC-04..05, SEC-10, TEST-01..04, TEST-10
**Success Criteria** (what must be TRUE):

  1. `.planning/DECISIONS.md` is committed and records a resolution and status for every row of the research register (R-01..R-52), including the three user-confirmed decisions (Go builds only its own routes; billing in v1; Elasticsearch default plus Infinity); `.planning/BLOCKERS.md` exists; `.gitignore` excludes `docs/apikey llm.md` and `.env*`; the CI gates fail a build that introduces a placeholder/fake in a production tree or a pickle load on untrusted data
  2. From a clean checkout, a preflight script reports host readiness (free disk, `vm.max_map_count`, RAM) with an actionable message for each failure, and `docker compose down -v && docker compose up` brings MySQL, Valkey, MinIO and Elasticsearch to healthy inside the recorded dev memory budget
  3. The schema is created from an empty database by a single migration owner, and the Go server's `--migrate` verification passes against that same schema
  4. Through Nginx, `GET /health` and `GET /api/v1/system/ping` are answered by Go with `X-API-Source: go`, `GET /system/healthz` is answered by Python, `GET /api/v1/language` names the answering engine, `GET /system/status` reports the live state of database, Redis, storage and docstore, and every response (including an unhandled error) uses the one decided envelope
  5. The SPA shell loads through Nginx with lazy routes and its HTTP client surfaces a non-zero envelope code as an error notification; the pytest, `go test` (with build-tag tiers) and frontend component harnesses all run green against the live stack

**Plans**: 24 plans (15 delivered + 9 gap-closure)
Plans:
**Wave 1**

- [x] 01-01-PLAN.md — Decision register (R-01..R-73), BLOCKERS.md, ignore rules, completeness gate

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 01-02-PLAN.md — Package legitimacy checkpoint, Python 3.13 toolchain, run_tests.py, wait helper

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 01-03-PLAN.md — CI guardrails: placeholder, pickle, no-sleep, secrets gates; make ci
- [x] 01-04-PLAN.md — Compose base (MySQL, Valkey, MinIO, ES), env catalog, preflight, wait_stack
- [x] 01-05-PLAN.md — routes.yaml, generated Nginx config and Vite proxy, SSE-safe proxy, TLS check

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 01-06-PLAN.md — Config, redacting logging, retrying pool, transactions, DB lock, migration runner, first real DB write
- [x] 01-10-PLAN.md — SPA scaffold, HTTP client (envelope, token, toast, 401 purge), vitest unit and live projects

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 01-07-PLAN.md — 38-table Peewee schema, baseline migration, schema.json export
- [x] 01-08-PLAN.md — Quart server: envelope, errors, CORS, probes, OpenAPI, boot sequence
- [x] 01-09-PLAN.md — Go Gin server: envelope, system routes, run modes, Go test tiers

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 01-11-PLAN.md — Generated GORM entities, verify-only --migrate, Go transactions
- [x] 01-12-PLAN.md — SPA shell: lazy routes, layouts, System status page, generated API types

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 01-13-PLAN.md — App image, init job, app compose, healthcheck, bind-mounted logs

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 01-14-PLAN.md — Live ingress, ownership, envelope, outage and TLS tests

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 01-15-PLAN.md — Clean-room exit gate x3, memory budget, browser check, final records

**Gap closure (from 01-VERIFICATION.md and 01-REVIEW.md)** *(Wave 1 plans are independent)*

- [x] 01-16-PLAN.md — DATA-03: restore real pooling, bounded reconnect, write-safe retry (CR-01, WR-01, WR-02)
- [x] 01-17-PLAN.md — Log redaction parity in Go and Python with shared vectors (WR-03, WR-04)
- [x] 01-18-PLAN.md — HTTP client: same-origin token, token-aware 401 purge (WR-21, WR-22)
- [x] 01-20-PLAN.md — Guard scripts: clean_room --runs validation, foreign-project refusal, run_tests exit 5, go-race -count=1 (WR-15, WR-16, WR-17)
- [x] 01-21-PLAN.md — Container: TLS fail-closed, log dir ownership, direct healthchecks, pinned Go port (WR-11..WR-14)
- [x] 01-22-PLAN.md — Python: 4xx envelope codes, migration runner db binding, startup hooks on serving loop (WR-07, WR-08, WR-09)
- [x] 01-23-PLAN.md — render_conf escaping and CI workflow setup (WR-18, WR-19)

**Gap closure Wave 2** *(blocked on 01-16: shares DECISIONS.md)*

- [x] 01-19-PLAN.md — Mark /system/version public_until_phase and enforce the marker rule (WR-05)

**Gap closure Wave 3**

- [x] 01-24-PLAN.md — Re-run exit gate x3, deferred findings, truthful records

**UI hint**: yes

Scope notes: merges research stages 0 and 1. The decision register has no REQ-ID of its own; it is mandated by the PROJECT.md "Documentation" constraint and is a hard exit criterion for this phase. Host blockers marked "user action" in STATE.md must be cleared before criterion 2 can pass. Docs to read first: `docs/spec.md`, `00-overview`, `03-backend`, `08-database`, `18-deployment`, `04-api/api-overview.md`, `04-api/endpoint-catalog.md`.

### Phase 2: Identity, Tenancy and Authorization

**Goal**: Users can create an account and securely access their own workspace through either server, and no user can see or change another tenant's data
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: AUTH-01..23, TEN-01..02, TEN-04..11, UI-02, UI-04, UI-06..09, UI-34..36, UI-42..43, SEC-01, SEC-09, E2E-01..02
**Success Criteria** (what must be TRUE):

  1. A user can register in the SPA and is given a tenant with an owner link in one atomic step, then log in and land on the home dashboard; refreshing the browser keeps them signed in, and visiting a protected route while signed out redirects to login
  2. The token issued by Go at login is accepted by a protected Python route; after logout the same token returns HTTP 401 on both servers; every non-public route on both servers returns 401 without credentials (verified by enumerating the route tables)
  3. A user can change their password, reset a forgotten password with an OTP, and create, list and delete API tokens from the settings pages; a request authenticated only by an API token resolves to the owning tenant
  4. An owner can invite a member, the member can accept, and the owner can change the member's role; actions outside the documented permission matrix return HTTP 403
  5. Requesting another tenant's resource by id is indistinguishable from not-found on every tenant-owned route that exists so far, verified by a cross-tenant test matrix generated from the route table

**Plans**: 28 plans (execution is wave order then plan number; 02-27 runs in wave 5 and 02-28 in wave 7, and the exit gate 02-26 is last in wave 13)
Plans:
**Wave 1**

- [x] 02-01-PLAN.md - CR-02 linear log redactor, WR-04/WR-24 vectors, truncated log fields
- [x] 02-02-PLAN.md - Hardening: WR-16, WR-19, WR-23, WR-26, WR-06
- [x] 02-03-PLAN.md - DECISIONS rows R-88..R-114, CONFIRMED set, B-15 landing points

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02-04-PLAN.md - SECRET_KEY, auth, mail, models and configurable rate-limit plumbing (R-94 defaults, dev overlay for per-IP values)
- [x] 02-06-PLAN.md - Token and password contract in Go and Python with shared vectors
- [x] 02-08-PLAN.md - Endpoint registry and generated policy for both stacks

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02-05-PLAN.md - D-20 npm set, itsdangerous declaration, Mailpit in the dev compose overlay only, mail helpers
- [x] 02-07-PLAN.md - WR-10 full schema verification, account test fixtures

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02-09-PLAN.md - Go register and login with rate limits, proven through Nginx
- [x] 02-11-PLAN.md - i18n runtime (en, zh), key-parity test, shared shell copy migration

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 02-10-PLAN.md - Go default-deny gate, cookie fallback, logout, user info
- [x] 02-27-PLAN.md - Existing pages and HTTP client copy migration, copy.ts removal, Vite proxy query fix (WR-20)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 02-12-PLAN.md - SPA auth guard, session recovery, 401 redirect, purgeSession toast option, browser test behind the guard
- [x] 02-14-PLAN.md - Python default-deny gate (503 on infrastructure errors), status and openapi.json authenticated, enumeration, Phase 1 test adaptation

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 02-15-PLAN.md - Go profile settings, password change, tenant info and list
- [x] 02-19-PLAN.md - Superuser startup hook, B-08 update
- [x] 02-28-PLAN.md - Account menu and sign out, System status at /system-status, root redirect

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 02-13-PLAN.md - Sign in and sign up page, home dashboard, live browser flow
- [x] 02-17-PLAN.md - Go OTP, SMTP mail and password reset against Mailpit

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 02-16-PLAN.md - Profile page, language and theme persistence
- [x] 02-20-PLAN.md - API token CRUD, API and beta credential resolution

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 02-18-PLAN.md - Forgot password page with live reset
- [x] 02-22-PLAN.md - Permission table, member list, invite, accept and decline

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 02-21-PLAN.md - API tokens page
- [x] 02-23-PLAN.md - Role change, remove, withdraw, leave

**Wave 12** *(blocked on Wave 11 completion)*

- [x] 02-24-PLAN.md - Team page and dashboard cards
- [x] 02-25-PLAN.md - Cross-tenant matrix, leak sweep, token log masking

**Wave 13** *(blocked on Wave 12 completion)*

- [x] 02-26-PLAN.md - Exit gate (clean_room --runs 3) and truthful records

**UI hint**: yes

Scope notes: the cross-language token and password-hash contract (R-33, R-34) needs phase research and shared test vectors. The cross-tenant matrix from criterion 5 is extended as an exit criterion by every later phase that adds a resource. Docs to read first: `16-auth`, `20-security`, `04-api` user/tenant files, `21-end-to-end-flows/user-registration.md`, `login.md`.

### Phase 3: Models, Knowledge Bases and Upload

**Goal**: A tenant can connect a real model provider, create a knowledge base whose index is provisioned with the right vector dimension, and upload documents into it
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: LLM-01..05, LLM-14..29, KB-01..09, TEN-12..13, TEN-16, STOR-01..02, STOR-06, STOR-08, STOR-10..11, DOC-01..08, DOC-14..16, IDX-04..06, IDX-08..09, UI-10..12, UI-37, SEC-02..03, SEC-06, TEST-08, E2E-03..04
**Success Criteria** (what must be TRUE):

  1. An owner can add provider credentials and set the tenant's default chat and embedding models in the settings UI; the key is masked in every API response and encrypted in MySQL; a real chat call and a real embedding call succeed for that tenant against the chosen provider (user-supplied key or local Ollama), with token usage recorded
  2. A user can create a dataset from the datasets gallery; creation rejects a duplicate name and an embedding model the tenant does not have, and a real Elasticsearch index exists afterwards with a `q_{dim}_vec` field matching the model's dimension and HNSW/cosine settings; the dataset can be listed, viewed, updated and deleted, and a second member of the tenant sees it
  3. A user can drag and drop one or more files into a dataset; each blob is stored in MinIO under a generated key and the document appears in the list in the not-started state at 0 progress; uploading the same content twice reuses the stored blob
  4. Upload rejects a disallowed extension with HTTP 400, an oversized file, a path-traversal filename, and a dataset the caller cannot access; nothing is stored in any of these cases
  5. Deleting a document removes its rows, and the blob is garbage-collected only when no other document still references it

**Plans**: 31 plans

Plans:
**Wave 1**

- [x] 03-01-PLAN.md — Packages, settings sections, secret box, env and Dockerfile
- [x] 03-02-PLAN.md — Key-shape log redaction (Python, Go, Nginx) and the base-URL guard
- [x] 03-03-PLAN.md — Workspace switcher and store
- [x] 03-04-PLAN.md — Registry rows, permission rows, Nginx limits and acting-tenant resolution

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 03-05-PLAN.md — Provider registry, shared error, retry and stream modules, chat driver and recording fake provider
- [x] 03-07-PLAN.md — Storage interface, MinIO and local drivers
- [x] 03-08-PLAN.md — DocStoreConnection port and Elasticsearch adapter with contract suite

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 03-06-PLAN.md — Embedding drivers
- [x] 03-09-PLAN.md — Encrypted credential store, model structure rows, composite ids and defaults

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 03-10-PLAN.md — Provider service: test before save, SSRF and rate guards
- [x] 03-11-PLAN.md — LLMBundle with usage recording
- [x] 03-15-PLAN.md — Upload safety rules

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 03-12-PLAN.md — Provider routes with e2e, matrix and leak sweep

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 03-13-PLAN.md — Models and default-model routes

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 03-14-PLAN.md — Dataset create, list and detail with index provisioning (E2E-03)

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 03-16-PLAN.md — Upload service and route (E2E-04)

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 03-17-PLAN.md — Document list and delete with blob garbage collection

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 03-18-PLAN.md — Dataset update and permanent delete

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 03-19-PLAN.md — Role, visibility and key-leak proof across all Phase 3 routes

**Wave 12** *(blocked on Wave 11 completion)*

- [x] 03-27-PLAN.md — live_model tier, gate step and key presence check

**Wave 13** *(blocked on Wave 12 completion)*

- [x] 03-20-PLAN.md — Models page: data layer, providers view and nav

**Wave 14** *(blocked on Wave 13 completion)*

- [x] 03-21-PLAN.md — Provider dialogs

**Wave 15** *(blocked on Wave 14 completion)*

- [x] 03-22-PLAN.md — Default models card and live Models-page journey

**Wave 16** *(blocked on Wave 15 completion)*

- [x] 03-23-PLAN.md — Datasets UI parts, dataset service and workspace-scoped hooks

**Wave 17** *(blocked on Wave 16 completion)*

- [x] 03-24-PLAN.md — Upload dialog

**Wave 18** *(blocked on Wave 17 completion)*

- [x] 03-30-PLAN.md — Datasets gallery, create dialog, route and nav entry

**Wave 19** *(blocked on Wave 18 completion)*

- [x] 03-25-PLAN.md — Dataset settings, delete dataset and delete document dialogs, gallery actions menu

**Wave 20** *(blocked on Wave 19 completion)*

- [x] 03-31-PLAN.md — Dataset workspace page, document table and workspace binding

**Wave 21** *(blocked on Wave 20 completion)*

- [x] 03-26-PLAN.md — Live and real-Chrome journeys

**Wave 22** *(blocked on Wave 21 completion)*

- [x] 03-28-PLAN.md — Decision records, litellm pin in CLAUDE.md, B-09 closure

**Wave 23** *(blocked on Wave 22 completion)*

- [x] 03-29-PLAN.md — Traceability test and phase exit gate (three clean-room runs)

**UI hint**: yes

Scope notes: the `DocStoreConnection` port and the Elasticsearch adapter are pulled forward from research stage 4 so that dataset creation (KB-03, E2E-03) is verified against a real index; the port's `search` signature must be defined here so Phase 5 does not reshape it. A real model source (R-50) must be chosen before this phase is planned. Docs to read first: `11-llm`, `09-storage`, `06-document-processing/upload.md`, `05-rag-pipeline/indexing.md`, `17-integrations`, `21-end-to-end-flows/create-knowledge-base.md`, `upload-document.md`.

### Phase 4: Ingestion Pipeline

**Goal**: A user can start parsing an uploaded document and watch it become searchable chunks, produced by a background worker that survives crashes, retries and cancellation
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: ING-01..16, PARSE-01..03, PARSE-09..13, CHUNK-01..02, CHUNK-16..21, IDX-01..03, IDX-07, IDX-14, DOC-09..13, DOC-20..23, KB-14..16, KB-19, UI-13..17, UI-19, DEPLOY-17, TEST-11, E2E-05..06
**Success Criteria** (what must be TRUE):

  1. A user can click Parse on a text-layer PDF longer than 12 pages and watch its status move from not-started through running with a live progress bar to finished; the document is split into page-range tasks, and its chunks are embedded with the dataset's real embedding model and present in Elasticsearch with dataset chunk and token totals updated
  2. The chunk inspector shows each chunk beside the original document with its bounding box on the correct page; a user can edit a chunk's text, add a manual chunk and disable a chunk, and each change is reflected in the index
  3. DOCX, XLSX, PPTX, HTML and TXT files parse to chunks with the `naive` chunker using the dataset's token size and delimiter; selecting a chunker that is not yet implemented is rejected explicitly rather than silently falling back
  4. Killing the worker mid-task leads to the task being reclaimed and completed with no duplicate chunks; a poison file fails terminally after the retry cap with its error visible in the UI; re-parsing a document leaves an identical chunk count; cancelling a running parse stops the worker and marks the document cancelled
  5. The task executor runs as its own container, a second executor can be added without configuration changes, and deleting a document or dataset removes its chunks from the index

**Plans**: 35 plans
Plans:
**Wave 1**

- [x] 04-01-PLAN.md — Phase 4 decision rows R-154..R-167, partial requirements, layering carve-out for `rag/svr`
- [x] 04-02-PLAN.md — Package audit table, blocking human checkpoint, seven approved packages at exact pins
- [x] 04-03-PLAN.md — `ingest` settings section, env catalogue, shared run/step/failure codes, new reasons
- [x] 04-04-PLAN.md — Doc-store `stats`, query escaping, vector mapping check, html highlight, log redaction of non-strings
- [x] 04-05-PLAN.md — Switch, checkbox, segmented control, choice-group options, right sheet, `canChangeDocument`

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 04-06-PLAN.md — `ParsedBlock`, `Chunk`, router, TXT parser, stdlib tokenizer, `naive` chunker, refusing factory
- [x] 04-23-PLAN.md — SPA merged locale trees per area and glob-discovered test-server handler areas (R-167)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 04-07-PLAN.md — Queue interface, Valkey Streams, owner-token task lock, reclaim
- [x] 04-08-PLAN.md — pypdfium2 PDF parser with aligned boxes, zoom-3 raster, thumbnail, PDF generator
- [x] 04-09-PLAN.md — DOCX, XLSX, PPTX, HTML parsers, archive and XML guard

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 04-10-PLAN.md — Task rows and attempts, parse/cancel/re-parse with confirmation, set-to-truth totals

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 04-11-PLAN.md — Pipeline: fetch, parse, chunk, embed, index; failure classifier; limiters

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 04-12-PLAN.md — Executor loop, heartbeat, roll-up daemon, reconciler, recovery

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 04-13-PLAN.md — Executor container, scaling, health, overrides, Valkey policy
- [x] 04-15-PLAN.md — `ParserConfig` validation, document list rows, document detail and PDF page count (service level)

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 04-14-PLAN.md — Parse, cancel and re-parse route; first end-to-end slice (E2E-05)

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 04-16-PLAN.md — Document detail and settings routes, list handler on the new rows, pins, matrix and leak coverage

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 04-17-PLAN.md — Document search switch (D-26), deletion with real chunks and running workers

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 04-18-PLAN.md — Chunk list, add, edit and switch with embed-before-write

**Wave 12** *(blocked on Wave 11 completion)*

- [x] 04-19-PLAN.md — Ingestion summary, runs, run details, embedding check, task status

**Wave 13** *(blocked on Wave 12 completion)*

- [x] 04-20-PLAN.md — Page images, original content, text preview

**Wave 14** *(blocked on Wave 13 completion)*

- [x] 04-21-PLAN.md — Format matrix and 13-page PDF journeys on the real stack
- [x] 04-24-PLAN.md — SPA services, mappers and the screen path builders

**Wave 15** *(blocked on Wave 14 completion)*

- [x] 04-22-PLAN.md — Kill, reclaim, poison, cancel, partial failure, re-parse, scaling
- [x] 04-25-PLAN.md — SPA polling hooks, workspace binding, failure placement and failure strings

**Wave 16** *(blocked on Wave 15 completion)*

- [x] 04-26-PLAN.md — Dataset page: parse controls, live progress, selection, summary, Parse again dialog
- [x] 04-33-PLAN.md — Live ingestion tier with the real embedding model

**Wave 17** *(blocked on Wave 16 completion)*

- [x] 04-27-PLAN.md — Real-stack live journey: parse a TXT to Finished from the dataset page, no reload
- [x] 04-28-PLAN.md — Parsing details sheet and parsing log page

**Wave 18** *(blocked on Wave 17 completion)*

- [x] 04-29-PLAN.md — Chunking-method dialog and parser configurator
- [x] 04-30-PLAN.md — Chunk inspector with page preview and box overlay

**Wave 19** *(blocked on Wave 18 completion)*

- [x] 04-31-PLAN.md — Chunk editor, add flow and unsaved-changes guard
- [x] 04-32-PLAN.md — Document viewer

**Wave 20** *(blocked on Wave 19 completion)*

- [x] 04-34-PLAN.md — vitest live and real-Chrome journeys

**Wave 21** *(blocked on Wave 20 completion)*

- [x] 04-35-PLAN.md — Traceability, memory measurement, records and three passing clean-room runs

**UI hint**: yes

Scope notes: thin by design: one engine, one embedding provider, one chunker, text-layer PDFs. Layout analysis, OCR and the other chunkers wait for Phase 6. One `ParsedBlock` and one `Chunk` type are defined before a second parser is written. Chunk ID construction (R-11) and the tightened Redis lock (R-12) need phase research. Docs to read first: `05-rag-pipeline`, `06-document-processing`, `10-cache-and-queues`, `21-end-to-end-flows/document-processing.md`, `indexing.md`.

### Phase 5: Retrieval and Cited Chat (Core Value Gate)

**Goal**: As a user, I want to ask a question about an uploaded document and receive an accurate, streamed, cited answer through the real pipeline (hybrid retrieve, rerank, generate) with no mocked stage, so that I can get a supported answer from my documents.
**Mode:** mvp
**Depends on**: Phase 4
**Requirements**: RETR-01..19, RETR-23, CHAT-01..23, CHAT-31, LLM-09, ING-21, TEN-03, KB-18, UI-05, UI-18, UI-20..25, DEPLOY-18, E2E-07..09, E2E-12
**Success Criteria** (what must be TRUE):

  1. On the retrieval-testing page a user enters a query against a dataset and sees ranked hits with term, vector and overall similarity; raising the similarity threshold drops hits and moving the vector/keyword weight changes the ranking; golden fusion tests fail if the documented weights are swapped
  2. A user can create an assistant bound to datasets, open a session, send a question and watch the answer stream token by token through Nginx (the first frame arrives before the last), stop generation mid-stream, and find the full turn with its references still there after a refresh
  3. The answer carries citation markers; clicking a citation opens a drawer with the chunk text and the highlighted region of the source PDF, and the cited chunk actually contains the stated fact; when retrieval finds nothing the assistant replies with its configured empty response
  4. Retrieval with a real rerank model reorders candidates, and retrieval that names another tenant's dataset ids returns nothing from that tenant's index
  5. One automated browser run against the real stack goes from registration through dataset creation, upload, parse and question to a cited streamed answer, using a real embedding model and a real chat model with no fake in any production path

**Plans**: 28 plans (execution is plan order; each plan is its own wave)

**Execution status (2026-12-11)** — All 28 execution summaries are complete. The October automated gate passed with 2,411 Python unit checks and six skips, 2,136 web unit checks, 905 integration checks, 869 ordinary E2E checks, 13 serial E2E checks, 17 Phase 3/4 live checks, 14 paid Phase 5 API/browser checks, 61 ingress checks, the Go tiers and all seven CI checks. BGE timing selected cap 16 and 3 GiB dev memory. The user accepted Phase 5 and its validation exceptions on December 11, when the approved local reranker was restored and verified.
Plans:

**Wave 1**

- [x] 05-01-PLAN.md — Wave 0: decision rows R-192..R-202 (R-26 closed, R-27 refined), fake provider gated stream and rerank endpoints, planted-fact corpus

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 05-02-PLAN.md — Fusion arithmetic with golden numbers, query builder, synonym source, `retrieval` settings

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 05-03-PLAN.md — `must_not` and `removed_kwd` filtering, Retriever over real Elasticsearch (two-stage search, prune, rerank blend, RRF)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 05-04-PLAN.md — `POST /api/v1/datasets/search`: service, route, registry row, isolation, matrix and leak-sweep coverage

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 05-05-PLAN.md — Rerank drivers (TEI, OpenRouter), `rerank` model type and TEI provider row, rerank in the retrieval route (fail closed)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 05-06-PLAN.md — Calibration probe with real `bge-m3` vectors for the similarity threshold default

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 05-07-PLAN.md — Assistant schema (migration 0003), visibility helpers, `dialog_service` with D-10 and D-23..D-26 rules

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 05-08-PLAN.md — Assistant routes under `/api/v1/chats`, Nginx families, e2e flow, isolation/matrix/leak coverage

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 05-09-PLAN.md — Sessions per user, read-time redaction, feedback, turn lock and rate guard, `ChatSettings`, session routes and harness

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 05-10-PLAN.md — Prompt, context and citation modules (marker canonicalisation, fallback insertion, pinned citation rules)

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 05-11-PLAN.md — Turn service and non-streaming completion: thin cited answer, empty response without a model call, BE-07

**Wave 12** *(blocked on Wave 11 completion)*

- [x] 05-12-PLAN.md — SSE streaming, deadline, stop persistence (cited subset), mid-stream failure frames, first-frame-before-last through Nginx

**Wave 13** *(blocked on Wave 12 completion)*

- [x] 05-13-PLAN.md — Citation adherence probe for the live chat model (temperature 0, 14 of 15 bar) and the D-05 switch rule

**Wave 14** *(blocked on Wave 13 completion)*

- [x] 05-14-PLAN.md — Package, TEI image and model audit table, blocking human checkpoint (incl. UI-22 Partial and TEI provider row), approved web install

**Wave 15** *(blocked on Wave 14 completion)*

- [x] 05-15-PLAN.md — TEI container in the stack, timing probe (R-52 closed), rerank cap and memory limit, real cross-encoder proof

**Wave 16** *(blocked on Wave 15 completion)*

- [x] 05-16-PLAN.md — Web SSE client, turn state machine, services and mappers, path constants

**Wave 17** *(blocked on Wave 16 completion)*

- [x] 05-17-PLAN.md — Web hooks (`useChatTurn`, queries, mutations) and test-server areas

**Wave 18** *(blocked on Wave 17 completion)*

- [x] 05-18-PLAN.md — Safe answer renderer, citation pills, marker hold-back, source gate

**Wave 19** *(blocked on Wave 18 completion)*

- [x] 05-19-PLAN.md — Assistant dialog (create and settings), range field, avatar picker, dataset checklist

**Wave 20** *(blocked on Wave 19 completion)*

- [x] 05-20-PLAN.md — Chat page shell: route and nav, assistant and chat rails, assistant-dialog mount, page states

**Wave 21** *(blocked on Wave 20 completion)*

- [x] 05-21-PLAN.md — Conversation header, delete confirmations, notices, stored message list

**Wave 22** *(blocked on Wave 21 completion)*

- [x] 05-22-PLAN.md — Message input, streaming turn, stop, refusals, live region, scroll behaviour

**Wave 23** *(blocked on Wave 22 completion)*

- [x] 05-23-PLAN.md — Source drawer with PDF highlight, sources row, feedback buttons

**Wave 24** *(blocked on Wave 23 completion)*

- [x] 05-24-PLAN.md — Retrieval-testing page and dataset entry button

**Wave 25** *(blocked on Wave 24 completion)*

- [x] 05-25-PLAN.md — Live tier: planted facts with real chat, embeddings and TEI rerank, OpenRouter rerank smoke call, SSE client live

**Wave 26** *(blocked on Wave 25 completion)*

- [x] 05-26-PLAN.md — Real-Chrome criterion-5 journey and deterministic stop, empty, retrieval and hostile-text scenes

**Wave 27** *(blocked on Wave 26 completion)*

- [x] 05-27-PLAN.md — Real-Chrome sharing journeys for D-23..D-26

**Wave 28** *(blocked on Wave 27 completion)*

- [x] 05-28-PLAN.md — Phase gate: pinned records, all tiers and CI gates, review checklist, human-only checks

Partial requirements (hand-offs recorded in DECISIONS.md R-230): RETR-03 (term weighting left to BM25 IDF), RETR-04 (small dictionary, no WordNet), RETR-09 (chunk-field conditions only; document metadata filter later), RETR-13 (formula built; tag and pagerank producers arrive in Phase 6), RETR-16 (several datasets of one workspace; several workspaces' indices in one call later), CHAT-05 (system prompt, prologue and empty response; prompt variables later), LLM-09 (TEI and OpenRouter rerank drivers; other direct drivers later), ING-21 (synonym cache; LLM cache and session store consumers later), UI-22 (GFM only; math, highlighting and image popovers later), UI-25 (core settings; temperature, top-p, penalty and max-token sliders later).

**UI hint**: yes

Scope notes: this is the PROJECT.md Core Value. No Phase 6, 7 or 8 work starts until criterion 5 passes. SSE framing (R-26) and citation marker (R-27) are fixed in the decision register before planning; the CPU rerank candidate cap (R-52) is timed and recorded here. Docs to read first: `07-retrieval`, `12-chat` (including `complete-chat-flow.md`), `11-llm` rerank, `21-end-to-end-flows/ask-question.md`, `rag-answer.md`, `chat-streaming.md`, `ragflow-one-request.md`.

### Phase 6: Deep Parsing and Chunking Breadth

**Goal**: As a workspace member, I want to ingest every documented file type with layout-aware parsing and choose any documented chunking strategy and enrichment, so that answers cite the richer content correctly.
**Mode:** mvp
**Depends on**: Phase 5
**Requirements**: PARSE-04..08, PARSE-14..26, CHUNK-03..15, CHUNK-22..28, LLM-10..11, LLM-13, LLM-32, STOR-09, DOC-17..19, KB-10..13, KB-17, ING-18, DEPLOY-08, SEC-08; plus the Phase 6 remainders of CHUNK-17, PARSE-09, PARSE-11, UI-14 (partial in Phase 4, D-27)
**Success Criteria** (what must be TRUE):

  1. A scanned PDF with no text layer is parsed into chunks through OCR; a PDF with tables yields HTML table chunks; page headers and footers are absent from chunk text; chunks follow reading order with positions that highlight the right region in the chunk inspector
  2. Each of the documented chunking methods (`naive`, `paper`, `book`, `laws`, `presentation`, `table`, `qa`, `resume`, `picture`, `manual`, `email`, `tag`, `one`, `audio`) produces the documented chunk boundaries on its own fixture file when selected in the chunking-method dialog
  3. Markdown, JSON, EPUB, CSV, image, audio and `.eml` files each parse to chunks; embedded figures are extracted, deduplicated, captioned by a real vision model and retrievable through the image endpoint
  4. With enrichment enabled on a dataset, chunks carry LLM-generated keywords, questions, tags and metadata that are visible through the tag and metadata endpoints, and RAPTOR summary chunks are indexed and returned by retrieval
  5. Starting the `deepdoc` compose profile and setting `DEEPDOC_URL` moves layout, OCR and table recognition out of the worker process, and a parse still completes end to end

**Plans**: 30 plans; 30 sequential waves because parser/config/route capability files and scoped records are shared writers.

**Planning status (2026-10-27):** Research and UI contract complete; structural checks30/30,90 task verifications,58/58 primary requirements plus RETR-13 producer handoff covered. No Phase6 native package/model acquisition or paid inference performed. Automatic entry completed the read-only audit/preparation and stops at the exact-candidate blocking-human approval in06-01 Task2.20 audit-tool tests pass; native acquisition/features have not started. Phase5 human UAT and Phase4 B36 remain pending.

**Execution status (2026-11-01):** 22/30 plans complete. Controlled generated tags and metadata, human precedence, source preservation and explicit provenance verified on real MySQL/Elasticsearch and rebuilt Chrome; marked unit2613/8 existing skips, web2193, integration9, affected services30, Chrome4 and CI7. No new packages/models/paid/ASR calls. Next23 dataset-wide enrichment jobs; full phase gate and human validation pending.

**Wave 1** *(admission audit and blocking-human acquisition checkpoint)*

- [x] 06-01-PLAN.md — Review acquisition and budget before native implementation
**Wave 2** *(blocked on Wave 1 completion and accepted06-01 snapshot)*

- [x] 06-02-PLAN.md — Start the approved CPU OCR service
**Wave 3** *(blocked on Wave 2 completion and accepted06-01 snapshot)*

- [x] 06-03-PLAN.md — Read scanned PDFs through the existing document UI
**Wave 4** *(blocked on Wave 3 completion and accepted06-01 snapshot)*

- [x] 06-04-PLAN.md — Preserve visual reading order and remove page furniture
**Wave 5** *(blocked on Wave 4 completion and accepted06-01 snapshot)*

- [x] 06-05-PLAN.md — Open extracted images and office figures securely
**Wave 6** *(blocked on Wave 5 completion and accepted06-01 snapshot)*

- [x] 06-06-PLAN.md — Inspect reconstructed PDF tables and crops
**Wave 7** *(blocked on Wave 6 completion and accepted06-01 snapshot)*

- [x] 06-07-PLAN.md — Choose whole-document chunks and inspect public pipeline templates
**Wave 8** *(blocked on Wave 7 completion and accepted06-01 snapshot)*

- [x] 06-08-PLAN.md — Ingest Markdown and technical manuals
**Wave 9** *(blocked on Wave 8 completion and accepted06-01 snapshot)*

- [x] 06-09-PLAN.md — Ingest structured JSON, CSV and Q&A pairs
**Wave 10** *(blocked on Wave 9 completion and accepted06-01 snapshot)*

- [x] 06-10-PLAN.md — Read EPUB books in chapter order
**Wave 11** *(blocked on Wave 10 completion and accepted06-01 snapshot)*

- [x] 06-11-PLAN.md — Read academic papers by section
**Wave 12** *(blocked on Wave 11 completion and accepted06-01 snapshot)*

- [x] 06-12-PLAN.md — Read legal structure and normalize Chinese text
**Wave 13** *(blocked on Wave 12 completion and accepted06-01 snapshot)*

- [x] 06-13-PLAN.md — Inspect presentation chunks per slide
**Wave 14** *(blocked on Wave 13 completion and accepted06-01 snapshot)*

- [x] 06-14-PLAN.md — Retrieve table rows with their headers
**Wave 15** *(blocked on Wave 14 completion and accepted06-01 snapshot)*

- [x] 06-15-PLAN.md — Caption pictures with a configured vision model
**Wave 16** *(blocked on Wave 15 completion and accepted06-01 snapshot)*

- [x] 06-16-PLAN.md — Transcribe audio into timestamped chunks
**Wave 17** *(blocked on Wave 16 completion and accepted06-01 snapshot)*

- [x] 06-17-PLAN.md — Read email envelopes and message bodies
**Wave 18** *(blocked on Wave 17 completion and accepted06-01 snapshot)*

- [x] 06-18-PLAN.md — Read structured résumé sections
**Wave 19** *(blocked on Wave 18 completion and accepted06-01 snapshot)*

- [x] 06-19-PLAN.md — Manage tags and produce retrieval rank features
**Wave 20** *(blocked on Wave 19 completion and accepted06-01 snapshot)*

- [x] 06-20-PLAN.md — Edit and inspect bounded document metadata
**Wave 21** *(blocked on Wave 20 completion and accepted06-01 snapshot)*

- [x] 06-21-PLAN.md — Generate keywords and questions when requested
**Wave 22** *(blocked on Wave 21 completion and accepted06-01 snapshot)*

- [x] 06-22-PLAN.md — Apply controlled tags and auto metadata
**Wave 23** *(blocked on Wave 22 completion and accepted06-01 snapshot)*

- [x] 06-23-PLAN.md — Run dataset-wide enrichment jobs safely
**Wave 24** *(blocked on Wave 23 completion and accepted06-01 snapshot)*

- [x] 06-24-PLAN.md — Retrieve RAPTOR summaries with real source citations
**Wave 25** *(blocked on Wave 24 completion and accepted06-01 snapshot)*

- [x] 06-25-PLAN.md — Delete derived results and download authorized artifacts
**Wave 26** *(blocked on Wave 25 completion and accepted06-01 snapshot)*

- [x] 06-26-PLAN.md — Select Docling or MinerU parsing (functional journey verified; 9/8 local parser budget deviation carried to final gate)
**Wave 27** *(blocked on Wave 26 completion and accepted06-01 snapshot)*

- [x] 06-27-PLAN.md — Select PaddleOCR or Mistral OCR models (PaddleOCR withdrawn, R-259; live Mistral check open)
**Wave 28** *(blocked on Wave 27 completion and accepted06-01 snapshot)*

- [x] 06-28-PLAN.md — Select Tencent ADP or SoMark parsing (withdrawn by the user and removed, R-259)
**Wave 29** *(blocked on Wave 28 completion and accepted06-01 snapshot)*

- [x] 06-29-PLAN.md — Select OpenDataLoader and figure-focused parsing
**Wave 30** *(blocked on Wave 29 completion and accepted06-01 snapshot)*

- [x] 06-30-PLAN.md — Prove the complete rich-document path and close the gate

**Cross-cutting constraints:** Only authorized sources and approved models/assets are used; errors remain typed with no silent fallback. Preserve explicit geometry, current source-leaf visibility, exact package/budget approval and previous paid evidence. Shared factory/config/record writers execute sequentially. No staging, commits or requirement checkbox edits.

Scope notes: highest research risk in the project (DeepDoc ONNX model acquisition, licence, CPU throughput, coordinate conventions); needs `--research-phase`. Models are provisioned in a build/init step, never downloaded at first parse. PARSE-26 and CHUNK-28 are satisfied by their Python implementations per the user decision; the Go mirrors are v2. Docs to read first: `06-document-processing` (all parser, OCR, layout, chunking files), `05-rag-pipeline`, `20-security/file-security.md`.

Moved from Phase 4 (D-27): traditional-to-simplified conversion and a dictionary Chinese tokenizer (CHUNK-17), embedded-image handling in DOCX and PPTX (PARSE-09, PARSE-11), the layout toggle and auto-keyword count of the parser configurator (UI-14).

### Phase 7: Agents and Workflows

**Goal**: Users can build an agent workflow on a canvas, run it and watch each node execute, give agents tools and sandboxed code, and trigger runs from outside
**Mode:** mvp
**Depends on**: Phase 5
**Requirements**: FLOW-01..37, AGT-01..39, MCP-03, LLM-33, RETR-21, UI-27..32, DEPLOY-07, SEC-07, TEST-06..07, TEST-09, E2E-10..11
**Success Criteria** (what must be TRUE):

  1. A user can create an agent from the agents list, drag Begin, Retrieval, LLM and Message nodes onto the canvas, connect and configure them, save, run, and watch node-started / node-finished events animate the graph while a cited answer streams; a DSL with a cycle or an unknown component is rejected before it runs
  2. An agent node with tools bound (knowledge-base retrieval plus at least one real external tool or MCP server) completes a multi-round tool-calling loop within `max_rounds` and returns a final answer; a supervising agent can call another agent as a tool
  3. Branching and iteration work as documented: Switch and Categorize forward control only along the matched branch, Loop and Iteration stop at their guard, parallel branches both execute, and a Fillup node pauses the run, waits for user input and resumes from its checkpoint
  4. A Code node runs LLM- or user-written Python in the sandbox and returns its output, while code that tries to reach the network, exceed the memory cap or outlive the timeout is stopped; the sandbox security tests pass against the running `sandbox` profile
  5. A webhook call triggers a run against an immutable snapshot of the canvas, and the run's trace, per-node timings, inputs and outputs are persisted and viewable afterwards in the run log, version list and session history

**Plans**: 24 across 17 waves
**UI hint**: yes

Plans:

- [ ] 07-01-PLAN.md — Confirm the Phase 7 execution baseline
- [ ] 07-02-PLAN.md — Validate and round-trip agent DSL
- [ ] 07-03-PLAN.md — Run a headless graph with typed inputs
- [ ] 07-04-PLAN.md — Create, edit and list tenant-scoped agents
- [ ] 07-05-PLAN.md — Stream the four-node cited-answer workflow
- [ ] 07-06-PLAN.md — Build the agent list and four-node canvas
- [ ] 07-07-PLAN.md — Run conditional branches and configure their forms
- [ ] 07-08-PLAN.md — Transform list, JSON and text data
- [ ] 07-09-PLAN.md — Execute bounded loops and iteration
- [ ] 07-10-PLAN.md — Run parallel paths and persist checkpoints
- [ ] 07-11-PLAN.md — Pause for input, resume and cancel safely
- [ ] 07-12-PLAN.md — Use templates, prompts and tags
- [ ] 07-13-PLAN.md — Read run traces and debug a single component
- [ ] 07-14-PLAN.md — Bind structured tools and run bounded agents
- [ ] 07-15-PLAN.md — Discover and call approved MCP and plugin tools
- [ ] 07-16-PLAN.md — Add web and academic retrieval tools
- [ ] 07-17-PLAN.md — Add translation, weather, market data and scoped SQL
- [ ] 07-18-PLAN.md — Invoke approved HTTP APIs and read pages
- [ ] 07-19-PLAN.md — Generate artifact outputs and transform model content
- [ ] 07-20-PLAN.md — Run the sandbox manager profile and isolation tests
- [ ] 07-21-PLAN.md — Bind Code node and tool to the sandbox
- [ ] 07-22-PLAN.md — Finish node editing and public release sharing
- [ ] 07-23-PLAN.md — Trigger an immutable workflow via a signed webhook
- [ ] 07-24-PLAN.md — Verify the real-stack agent and webhook journeys

Scope notes: the DSL schema with golden fixtures and a headless `Graph` engine come before any canvas UI. Plans 07-01 to 07-06 establish a cited workflow on the canvas. Later plans add branching, iteration, pause and resume, agents and tools, sandboxed Code, external nodes, shared releases, and immutable webhook runs. The Code node executes only through the sandbox profile. AGT-39 and FLOW-37 use the Python engine in v1. The Go Eino mirror belongs to v2. For third-party tools, retain real verification where credentials are available and track missing prerequisites in `BLOCKERS.md`. See [Phase 7 validation](phases/07-agents-and-workflows/07-VALIDATION.md).

### Phase 8: Go Surface, CLI, Integrations, Billing and Production Deployment

**Goal**: The whole documented surface is reachable: operators drive the system from the CLI and admin console, external clients use search bots, MCP, channels and metered API keys, the second doc engine works, and the stack deploys from a clean machine using the documented instructions
**Mode:** mvp
**Depends on**: Phase 6, Phase 7
**Requirements**: CLI-01..18, ADMIN-01..07, SRCH-01..07, MCP-01..02, BILL-01..10, CONN-01..06, CHAN-01..12, TMPL-01..04, AUTH-24..25, TEN-14..15, DOC-24, STOR-03..05, STOR-07, ING-17, ING-19..20, IDX-10, IDX-15, RETR-20, RETR-22, LLM-06..08, LLM-12, LLM-30..31, LLM-34..35, CHAT-24..30, SYS-09, API-14, UI-26, UI-33, UI-38..41, UI-44, DATA-07, DEPLOY-01, DEPLOY-06, DEPLOY-09..10, DEPLOY-19..21, SEC-11, TEST-05, TEST-12
**Success Criteria** (what must be TRUE):

  1. Using the CLI binary against the running stack, a user can log in, create a dataset, import and parse a file, list its chunks and run `SEARCH ... ON DATASETS`, in REPL and single-command modes with `table`, `plain` and `json` output; in admin mode an admin can list services and users and ping dependencies
  2. With only a beta token, an external client gets an answer from the search-bot ask endpoint, a cited answer from the public chatbot endpoint and the shared chat page, and can call dataset search as a tool through the MCP server; the OpenAI-compatible completions endpoint answers a standard client
  3. A metered API key is shown once and stored only as a hash; exceeding its rate limit returns HTTP 429; calls deduct from a prepaid credit ledger and return HTTP 402 at zero; a verified Stripe test-mode webhook credits the account exactly once; the usage dashboard shows the resulting events
  4. Switching the compose profile to Infinity and re-running the upload-to-cited-answer flow passes unchanged; a user can manage search apps, chat channels, connectors, compilation templates and files in the UI, every data view shows loading, error and empty states, and a channel bot starts and stops from its database row without a server restart
  5. On a clean machine the documented setup instructions build the production image and bring up the full stack; all twelve documented end-to-end flows pass against it; `BLOCKERS.md` lists everything that could not be verified on this host (for example the `gpu` profile, channels and OAuth providers that need third-party credentials)

**Plans**: TBD
**UI hint**: yes

Scope notes: the largest phase (117 requirements across about ten independent subsystems); expect it to decompose into many parallel plans, one per subsystem. How Go search bots and MCP obtain retrieval without calling Python over HTTP (R-04) must be settled by phase research. Billing (BILL-01..10) is a new subsystem specified only by `docs/apis.md` from about line 140 and needs its own research; Stripe verification needs a user-supplied test-mode key. Mirror rows (ING-19, IDX-15, LLM-35, ADMIN-01 Go half) are satisfied by their Python implementations. UI-44 is applied view by view in every earlier phase; this phase is where it is audited across all views. Docs to read first: `15-cli`, `17-integrations`, `18-deployment`, `04-api` (search, bot, connector, MCP, plugin, langfuse, stats, system files), `docs/apis.md`.

## Coverage

543 of 543 v1 requirements mapped, each to exactly one phase (verified by script: ranges expanded and diffed against the IDs in REQUIREMENTS.md; 0 orphans, 0 duplicates, 0 unknown IDs).

| Phase | Requirements |
|-------|--------------|
| 1 | 46 |
| 2 | 48 |
| 3 | 65 |
| 4 | 60 |
| 5 | 61 |
| 6 | 54 |
| 7 | 92 |
| 8 | 117 |

**Scope update (2026-10-05):** IDX-11, IDX-12, IDX-13, DEPLOY-05 and SYS-08 were moved to v2, following the user decision that only Elasticsearch and Infinity are v1 doc stores. **Open scope question for the user:** ING-20 (NATS JetStream queue) and DEPLOY-09 (`ragflow-go` profile with NATS) remain in Phase 8; confirm or move to v2 before Phase 8 is planned.

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8. Phases 6 and 7 both depend only on Phase 5 and may run in either order.

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Reconciliation, Guardrails and Dual-Stack Foundation | 24/24 | Complete | 2026-10-07 |
| 2. Identity, Tenancy and Authorization | 28/28 | Verified; human UAT pending | 2026-10-08 |
| 3. Models, Knowledge Bases and Upload | 31/31 | Complete | 2026-10-10 |
| 4. Ingestion Pipeline | 35/35 | Complete; three clean-room passes with an adjusted runner (R-262, R-263) | 2026-12-12 |
| 5. Retrieval and Cited Chat (Core Value Gate) | 28/28 | Passed with accepted validation exceptions | 2026-12-11 |
| 6. Deep Parsing and Chunking Breadth | 30/30 | Complete; live Mistral check open (R-261) | 2026-12-25 |
| 7. Agents and Workflows | 0/24 | Planned | - |
| 8. Go Surface, CLI, Integrations, Billing and Production Deployment | 0/TBD | Not started | - |
