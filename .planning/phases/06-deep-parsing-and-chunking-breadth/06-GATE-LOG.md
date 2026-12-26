# Phase 6 exit gate evidence

## December 12, 2026 local verification

The exit gate is open. The app, executor, DeepDoc, and TEI were healthy on the regular Docker configuration.

| Check | Result |
|---|---|
| Plans 06-28 and 06-29 unit, integration, and browser tests with `-m 'not live_model'` | 31 passed in 28.83 s |
| `pytest -m 'e2e and not live_model' test/testcases/test_spa_phase6_browser.py -q` | 1 passed in 7.01 s |
| Phase 6 records and traceability with `PHASE6_GATE=1` | 9 passed. The summary check failed because the live evidence for 06-28 and 06-29 is still pending. |
| Password-reset regression through Mailpit | 5 passed in 5.05 s |

The new Chrome test starts parsing a two-page image-only PDF from the dataset UI. The real worker and DeepDoc read the lighthouse measurement from page 2. The test verifies that retrieval puts the OCR text into the local test provider's prompt and that the streamed answer's citation opens the original page with a highlight inside the image. Answer generation uses a deterministic loopback provider. [Browser test](../../../test/testcases/test_spa_phase6_browser.py)

Local evidence is under `ragflow-logs/phase6-resume-*.log`. This session made zero paid model calls and zero external parser submissions.

## December 12 remaining gates (historical)

- The Tencent LKEAP, SoMark, and OpenDataLoader endpoints are unconfigured. Phase 6 still needs the real provider and vision evidence required by plan 06-30. The earlier parser packet recorded nine submissions against eight approved. A new allowance is required before another live parser submission.
- The real SMTP reset gate needs an authenticated sender in local `docker/.env`. The stack currently delivers reset mail through Mailpit. [Blocker B-20](../../BLOCKERS.md#b-20-real-smtp-delivery-of-password-reset)

## December 20, 2026 resumed verification

The existing Docker volumes were retained. The full CPU, Elasticsearch, Mailpit, TEI and DeepDoc stack was restored and the app and executor were rebuilt for the vision-probe PNG, Office captions and the independent Office opt-in. Final app image `sha256:44f45d0dcc5a547ccb28a3d27736ebacffcea45165567084af5da142af7abc1d`. The stack returned to its regular profiles.

| Local check | Observed result |
|---|---|
| Focused plans 06-28 and 06-29 and scanned-PDF Chrome journey | 32 passed in 38.49 s |
| All Phase 6 unit, integration and ordinary browser tests before Office fix, excluding live_model | 585 passed, 2 existing exit-only skips, 6 deselected in 300.12 s |
| Five-repeat DeepDoc table quality and isolation guard plus ledger tests | 8 passed in 19.58 s. Per-page p50 1.929 s, p95 2.010 s, observed container lifetime memory peak 1,447.508 MiB within the 3 GiB / 2 CPU limit. The worker lacks ONNX, OpenCV and Whisper runtime imports. |
| Office caption regression | Red: both DOCX/PPTX cases observed zero inference requests. Green on rebuilt stack: 17 passed in 74.53 s, including model selection in Chrome, one request per duplicate image digest, ownership and affected PDF/picture regressions. |
| Focused Office/ledger unit regression | 11 passed in 0.12 s |
| Full Python unit tier after Office fix | 2,863 passed, 8 existing skips, 2,140 deselected in 79.95 s |
| Full web unit tier | 114 files, 2,213 tests, 49.21 s |
| Focused web unit tier | 77 passed in 13.23 s; TypeScript and Vite production build passed during the final app image build. |
| CI and security/async lint | 7/7 gates passed, security/async lint passed |

The original browser screenshots were preserved in the repository. The 28 refreshed December 20 screenshots are in `ragflow-logs/phase6-resume-20261220-screenshots/`. The new Office model is opt-in through the dedicated `office_image_model` setting for DOCX/PPTX documents and dataset defaults. Original paragraphs/slides and owned image assets are retained, captions are bounded plain text, and duplicate images share a single vision call within a document.

### Real provider evidence

| Selected live check | Result |
|---|---|
| PDF figure and standalone image | 2 passed in 26.69 s, page-2 orchard harvest 9100 kg, owned figure PNG and standalone lighthouse caption with 52 and 73 facts. The first save probe returned HTTP 400 from a malformed PNG; the valid 64x64 PNG fixed the product path. |
| Controlled enrichment and two-level RAPTOR | 2 passed in the 22.61 s run; the cited-answer case initially failed because the test relay refused upstream streaming. Keywords, question, allowed generated tags, numeric metadata 52 with provenance, unchanged source, both RAPTOR levels and their original leaves verified. |
| Scanned PDF cited answers | Passed in the 16.38 s two-case run; two real streamed-provider answers cited the original page 2 facts 52 metres and 9100 kg. The résumé assertion initially incorrectly included its structural heading in the source-span check. |
| Unstructured résumé | 1 passed in 4.72 s after testing source spans beneath the documented section heading; exact source-backed extraction and no invented phone. |
| Rich PDF end-to-end with real embeddings and local TEI reranking | 1 passed in 14.64 s. Real BGE-M3 embeddings, real DeepDoc, Elasticsearch retrieval, local BGE reranker and real answer all reached the normal application entry points. App logs confirm TEI inference. |
| DOCX vision caption and dedup | 1 passed in 9.61 s, both original annotated image facts plus authorized PNG and original text. PPTX used the same implementation in the deterministic Chrome/worker case. |

The user approved **up to $1 and six additional parser submissions** after provider costs are confirmed. The selected OpenRouter endpoints and price ceilings are recorded in [06-30-LIVE-APPROVAL.json](06-30-LIVE-APPROVAL.json). A fail-closed test-only relay reserves a conservative upper bound before each request, including saves and failed attempts. The retained [non-secret ledger](06-30-LIVE-OBSERVED.jsonl) records 6/6 vision, 17/20 chat-class, 3/12 conservatively counted embedding requests, and 1/6 new parser submissions. 25 upstream responses reported success and 1 was HTTP 400. Successful provider-reported spend totals **$0.01145779**. Maximum reserved spend including the failed request is **$0.578**. No cost was reported for the failed request. The old 9/8 parser exception remains historical and is separate from this allowance. The figure, picture, enrichment, résumé, RAPTOR and first scanned-answer tests used deterministic embeddings; the final rich PDF hybrid test used real embeddings and reranking.

### Remaining external prerequisites

- Tencent LKEAP and SoMark endpoint/version/credential variables are unset in `docker/.env`. PaddleOCR and Mistral fixture credentials (`DEVRAG_LIVE_OCR_KEY`, `DEVRAG_LIVE_OCR_MODEL`, per provider) are unavailable. Their local selections, normalization and failure behavior were exercised. OpenRouter credentials are available and cannot authenticate these separate services. No new provider signup or external submission occurred.
- OpenDataLoader 2.6.0 still lacks a configured, verified hybrid endpoint. Metadata-only CPU resolution succeeded for 120 packages in 8.99 s (candidate lock SHA-256 `57e9d0c7c2e63f0ee2b94a8188341ba62783c0f795e3b4b4abdb2053c97db021`, local `ragflow-logs/phase6-odl-audit-20261220/requirements-candidate.txt`). The candidate includes Docling 2.159.1, EasyOCR 1.7.2, PyTorch 2.16.0+cpu and torchvision 0.29.2+cpu. The 2.6.0 OpenDataLoader wheel metadata identifies Apache-2.0 and SHA-256 `62f0dced57016ef7d35e07827a656029b96ef8b49702093a30210a773082f6aa`. The remote hybrid image manifest request returned denied. The dependency/model asset audit and exact runtime/weights are still required before acquisition under the existing Phase 6 admission condition. The host has roughly 6 GiB free, at the previously approved optional-acquisition free-space floor, and upstream documents 1–2 GB just for hybrid model weights. No Docker data was pruned. [Upstream package](https://pypi.org/project/opendataloader-pdf/2.6.0/) · [Hybrid runtime resource requirements](https://opendataloader.org/docs/hybrid-mode).
- Real PPTX caption evidence remains pending because the approved six vision requests were consumed, including the failed save and repeated save probes. The local PPTX test uses the same real worker/DeepDoc/image path and a deterministic vision response.
- Prior pinned Docling/MinerU and ASR evidence remains valid as retained evidence; the earlier parser overrun and accepted ASR spelling exception are carried forward. The current stack has no configured optional Docling/MinerU endpoint.
- Human-only Phase 6 acceptance remains pending. The assistant's visual/source review is in [06-HUMAN-UAT.md](06-HUMAN-UAT.md).

Phase 6 remains at 27/30 completed plans. Plans 06-28 and 06-29 require the missing provider/runtime evidence before summaries and R-259/R-260. R-261 and the 06-30 summary require the remaining final gates.

### December 20 final opt-in correction

The [GSD review](06-30-REVIEW.md) identified a legacy setting that could have triggered unintended Office inference. The rebuilt app and worker now require the dedicated `office_image_model` setting. Chrome confirmed zero calls for inherited legacy settings, followed by exactly one call on explicit opt-in for both DOCX and PPTX (2 passed in 24.19 s). This regression used a local provider. The earlier live DOCX result used the initial shared selector. The six vision slots are exhausted, so live evidence for the final selector remains pending.

The full pre-correction non-serial integration run passed 999 tests in 755.51 s. The final production build, generated OpenAPI and TypeScript, 2,213 frontend tests in 54.07 s, 2,865 Python unit tests with eight existing skips in 88.07 s, 12 focused ledger tests in 1.80 s, security/async lint, Go internal race tests and CI 7/7 passed. The explicit exit traceability run passed nine checks and failed the missing 06-28/29 summary check in 0.30 s.

### December 20 final local verification and exceptions

The app and sole executor were restored to image `sha256:44f45d0dcc5a547ccb28a3d27736ebacffcea45165567084af5da142af7abc1d`. All nine regular services passed `scripts/wait_stack.sh --timeout 30`. Logs are local under `ragflow-logs/phase6-optin-*`.

| Check | Evidence |
| --- | --- |
| Python ordinary E2E, `-m 'e2e and not serial and not live_model'` | 1,017 passed in 1,250.87 s. The 28 changed captures were copied under `ragflow-logs/phase6-optin-screenshots/` before restoring tracked PNGs. |
| Affected non-serial integration after rebuild, Phase 6 files 05, 15, 28, 29 and 30 | 19 passed in 30.21 s. |
| Python `-m 'serial and not live_model'` | 27 passed, one failed in 260.55 s. After the ordinary suite, the executor reached its 384 MiB cgroup limit, sampled at 364.7 MiB over 31 samples. No OOM kill. After serial stack restoration, `pytest -qs test/integration/test_executor_memory.py` passed in 89.66 s at 204.2 MiB cgroup peak and 188.1 MiB sampled over 44 samples. The inspector rerun overlapped part of this retry. A second isolated retry passed in 63.65 s at 205.9 MiB cgroup peak and 192.9 MiB sampled over 31 samples. The original 60% threshold remains unchanged. See the sustained retest below for resolution on the mixed-workload configuration. |
| Go with temporary host configuration, `go test -p 1 -count=1` | Passed integration,e2e on ./... (171.36 s), manual (1.04 s) and cgo (0.81 s) on ./internal/testutil/... |
| UI and guards | 79 focused dialog and parse configuration checks passed in 15.40 s. Four provider key tests passed in 0.81 s, 50 clean-room guard and Compose tests passed in 2.64 s. TypeScript passed. |
| Final static and exit checks | OpenAPI check, CI 7/7, security and async lint passed. PHASE6_GATE=1 records and traceability had 9 passes and one missing-summary failure in 0.31 s. |

**Unmetered provider attempt.** The full `npm run test:live` ingress suite included the older Models journey. It read the real OpenRouter key outside the Phase 6 relay. The Models setup PUT returned 502. The suite had 56 passes and five failures in 124.16 s, four in Models and one page 13 preview HTTP 503. The failed save targeted Llama 3.1 8B and BGE-M3. The exact upstream call count and charge are unknown. A subsequent read-only OpenRouter key report showed weekly usage of $0.01145779, equal to successful ledger usage, and daily usage of $0. No extra charge was visible then. The $0.578 reservation applies only to the metered packet. The failed setup is an additional exception. Do not replay it under this packet.

The local inspector retry passed 4/4 in 38.14 s. The new `LIVE_BASE_URL=http://127.0.0.1:8088 npm --prefix web run test:ingress` passed 57/57 in 120.76 s across 14 files. It excludes the four real Models checks and explicitly disables paid key access. The full live suite now requires ALLOW_PAID_WEB_TESTS=1 before reading credentials, and clean-room execution checks the flag before Docker. The flag does not enforce a spending limit. Keep it off without separate authorization and budget controls.

### December 20 sustained executor retest

A Chinese laws document alone raised the restored worker cgroup peak from 206.7 to 277.6 MiB (1 passed in 7.41 s), above the old 230.4 MiB target. The dev Compose override now accepts DEV_EXECUTOR_MEM_LIMIT with the Phase 4 default of 384m. The ignored local docker/.env selects 768m for Phase 6. Production Compose is unchanged. This adjusts capacity, without reducing memory use or changing the 60% criterion.

The Compose regression failed on the fixed limit before the change. Afterward 50 Compose and clean-room checks passed in 2.46 s, CI 7/7 and security/async lint passed. Rendered default and override were 402653184 and 805306368 bytes. Only task-executor was recreated on the same image. Container ID and start time remained identical across both commands below.

- `pytest -q --tb=short -m 'e2e and not serial and not live_model'` passed 1,017 tests in 1,273.46 s. Local copies of 28 refreshed captures are in `ragflow-logs/p6-sustained-screenshots/`.
- `pytest -qs --tb=short test/integration/test_executor_memory.py` passed in 85.74 s. Cgroup peak 382.640625 MiB (49.8% of 768 MiB), 42 samples peaking at 373.1 MiB, zero max or OOM events. This closes the one previously failed serial check for this configuration.
- `python scripts/record_memory.py --phase4` passed during and after the workload. Phase 4 measured 2,674.1 then 2,451.7 MiB against 3,891 MiB. DeepDoc measured 566.9 then 386.9 MiB and TEI 180.9 then 359.6 MiB, each below 3,072 MiB. Full totals were 3,421.9 and 3,198.2 MiB. All nine services healthy. About 3 GiB disk free remains below the optional acquisition floor. No pruning, volumes removed or new paid tests.

### December 20 disk cleanup

Free space rose from 3.60 to 6.93 GiB after clearing the Go build cache, 12 inactive npx tool directories and Brave's HTTP and code caches. All nine Docker services remained healthy. No Docker resources were removed. The Python cache was in use and left intact. The host is above the 6 GiB floor with less than 1 GiB to spare, insufficient for the estimated OpenDataLoader weights and runtime while preserving that floor. No models were acquired and no provider calls made. The GSD records check still has nine passes and one failure for the missing 06-28 and 06-29 summaries.

### December 20 OpenDataLoader verification and disk recovery

Docker reclaimed 10.85 GB of unused build cache. Container IDs, tagged images and volume names matched across cleanup. Free disk rose from 5.12 GiB to 16.16 GiB before acquisition and settled near 14 GiB with the pinned runtime retained. The [approved one-page OpenDataLoader trial](06-29-ODL-VERIFICATION.md) passed. The retained response passed the DeepDoc regression and a separate Chrome-to-index replay. Normal Compose settings were restored. All nine services were healthy, 45 focused checks passed in 28.31 s, and CI passed 7/7. The allowance now records 2/6 parser submissions, with $0 incremental spend. The real cloud services and the live application journey remain open. No further OpenDataLoader conversion is covered by this single-test approval.

### December 25 cloud services reduced to Mistral

- The user withdrew Tencent, SoMark and hosted PaddleOCR (R-259). They were removed on branch `feat/mistral-only-cloud-ocr`.
- Live Mistral attempt: the key is valid, but the provider refused with HTTP 402 because API pay-as-you-go is off on the account's Free plan. No page was processed. Two reservations were recorded with cost 0.
- Live SoMark attempt: failed with `native_unavailable`; one reservation recorded. Parser submissions are now 5 of the 6 approved on December 20.
- Images: Docker Hub was unreachable, so the app and DeepDoc images were refreshed from the existing local images with the new source and a new web build. Dependencies and the Go binary did not change. A full build from the Dockerfiles is still to be repeated.
- Full Python integration on the refreshed images, `-m 'integration and not live_model'`: 1,028 passed, 1 deselected in 1,200.52 s.
- The user approved a seventh parser submission on December 25 for the live Mistral check. The second live Mistral attempt was refused at the provider save check (`provider_refused`; the app does not log Mistral's status code). Mistral's account page showed API pay-as-you-go off and no payment method just before it. The 3-page PDF was not sent. Both reservations are recorded with cost 0, so all 7 approved submissions are now reserved and the live Mistral check stays open.
- The user chose on December 25 to skip the live Mistral check for now and continue. Mistral stays selectable and is recorded as not verified against the real service. This is a deferral, not a pass.
- Source highlights: the 2 px border inside each box covered small text. It is now a 1 px outline outside the box (`page-preview.tsx`, with a regression test). Two Phase 6 Chinese strings now use 你 like most of the app.
- After redeploy: web unit project 2,248 passed; TypeScript passed. Phase 6 browser flows, run in three parallel groups: 35 passed, 3 timed out (06-19, 06-26, 06-27). Those three files then passed alone (5 passed).

### December 25 closing run

| Check | Result |
| --- | --- |
| Real PPTX caption, `test_real_pptx_caption_deduplicates_embedded_images` | 1 passed in 39.20 s; 2 of the 3 newly approved vision calls used, 0.0043 USD |
| Live OpenDataLoader 2.6.0 through the whole application | 1 passed in 43.77 s; one conversion request, cost 0; service stopped and normal settings restored |
| E2E, `e2e and not serial and not live_model`, two halves | 438 passed in 570.67 s and 577 passed in 1,044.88 s, 1,015 in total |
| E2E, `e2e and serial and not live_model` | 13 passed in 240.82 s |
| Python unit; web unit | 2,948 passed, 8 skipped; 2,248 passed |
| `PHASE6_GATE=1` records and traceability; CI; OpenAPI; security and async lint | 10 passed; 7/7; current; passed |

The first run of the 577-test half failed in many places because the host disk filled to 94 MB free. It was stopped and rerun in full after space was freed. The full integration suite (1,028 passed) ran before the citation (R-300) and highlight fixes; afterwards the 24 chat integration tests passed. Go code did not change and Go tests were not rerun. A clean image build from the Dockerfiles was not done.
