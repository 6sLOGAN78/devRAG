---
phase: 06-deep-parsing-and-chunking-breadth
reviewed: 2026-12-19T20:43:37Z
depth: standard
files_reviewed: 15
files_reviewed_list:
  - api/db/services/provider_service.py
  - rag/parsers/backends/figure.py
  - rag/svr/pipeline.py
  - test/helpers/phase6_live_budget.py
  - test/integration/test_phase6_15.py
  - test/integration/test_phase6_30.py
  - test/testcases/test_live_phase6.py
  - test/testcases/test_phase6_05_flow.py
  - test/unit_test/test_phase6_29.py
  - test/unit_test/test_phase6_live_budget.py
  - web/src/components/chunk-method-dialog/chunk-method-form.tsx
  - web/src/components/parse-configuration/index.tsx
  - web/src/components/parse-configuration/parse-configuration.test.tsx
  - web/src/locales/areas/en/chunking.json
  - web/src/locales/areas/zh/chunking.json
findings:
  critical: 1
  warning: 4
  info: 0
  total: 5
status: corrected
remaining_findings: 0
---

# Phase 6 resume code review

Review covers the December 20 changes preceding the corrective edits. Findings reference the reviewed snapshot. Related call sites, parser limits, and tenant model resolution were traced. No provider calls or service tests were initiated by the reviewer.

## Critical issues

### CR-01 (BLOCKER) Legacy vision settings activate Office inference

**File** `rag/svr/pipeline.py:149`, `api/db/services/document_service.py:119–128`, `web/src/components/parse-configuration/index.tsx:144`

Before the Office path was added, `image_model` selected a PDF figure or standalone picture model. A dataset's parser configuration is copied to all uploaded documents. A previously configured figure dataset can therefore already contain DOCX or PPTX documents with that value, although those documents previously extracted images without external inference. Re-parsing an unchanged Office document now submits its figures and nearby text to the configured model and incurs paid usage without the Office opt-in. The shared selector also conflates the two preferences in the dataset dialog.

**Fix** Introduce a dedicated `office_image_model` field with an empty default, gate the Office worker path on that field, expose it separately in the API and UI, and add a regression covering an inherited legacy PDF `image_model` on an Office document. The legacy configuration should still produce its original extraction and generate zero vision requests. The follow-up verification below covers this change.

## Warnings

### WR-01 (WARNING) Existing asset limit can reject a document after paid inference

**File** `rag/svr/pipeline.py:149–169`, `rag/parsers/ooxml_images.py:92–97`

The Office collector checks normalized unique bytes, while the pipeline enforces the 24 MiB limit across occurrences. For example, a valid 4 MiB normalized image repeated seven times passes the collector's byte check and is subsequently rejected by the pipeline's cumulative occurrence limit. The new Office caption work occurs between these checks, so a deterministically rejected document can already consume vision calls.

**Fix** Apply the cumulative asset count and occurrence-byte bounds before initiating caption calls. Retain the original cumulative bound when multiple block batches are consumed.

### WR-02 (WARNING) Approved packet fields are not fully enforced by the relay

**File** `test/helpers/phase6_live_budget.py:152–155`

The relay checks approval status, maximum dollars, and parser submissions with an `assert`. It does not compare the packet's allowed model, provider, price ceilings, per-request reservations, and model-call limits against its hardcoded policy. Changing any of those fields in the on-disk approval would leave the old policy active, and `assert` is removed by optimized Python execution. The current packet matches the constants and the reservations are mathematically conservative for those exact rates.

**Fix** Use an explicit validation function that raises `BudgetRefused` if any relevant packet field is missing or differs from the enforced policy. Cover a changed approval field with a local unit case that makes no upstream request.

### WR-03 (WARNING) Provider HTTP 200 can misstate result evidence

**File** `test/helpers/phase6_live_budget.py:234–248`

The non-stream relay records `response.status` before verifying that the response includes the expected data or choices. An upstream 200 with an error object or missing result is recorded as success and returned downstream with HTTP 200 despite the synthesized refusal. A non-object JSON payload can also raise an uncaught `AttributeError`. Reservations remain conservative, but the retained outcome and summary can miscount successful requests.

**Fix** Validate the object and expected response structure before recording successful status. Record an unusable provider result with a finite failure status and preserved numerical usage, and return a matching refusal status. Exercise error, malformed shape, and success with a mocked connection.

### WR-04 (WARNING) The retained budget checkpoint can lag actual spend

**File** `test/helpers/phase6_live_budget.py:31–58`

The live ledger is ignored by Git. Reservation writes are flushed and synchronized under an exclusive lock, and a missing ledger is restored from the retained copy. However, the retained copy is only refreshed manually after selected calls. If execution stops after an upstream call and the ignored ledger is later lost, a stale retained copy permits replaying already consumed slots. At the review time the checkpoint was current, so this does not invalidate the observed session.

**Fix** Keep the retained reservations authoritative and synchronously durable before forwarding paid requests, or constrain resume to the same intact local ledger until a verified archival checkpoint has been written. The single-checkout lock prevents simultaneous overspend within that checkout. Test interrupted archival recovery without a real call.

## Review conclusion

The provider save-time replacement image is decoded by a regression test. The Office caption helper preserves original text and slide structures, checks bounded plain captions, and deduplicates requests by normalized image digest. The vision driver resolves the selected model through the acting tenant's `LLMBundle`, and the retrieval reranker fails closed on actual invocation failure. The approved relay's fixed request upper bounds are below the reserved amounts and locking protects reservation counts within an intact checkout. The blocking compatibility issue requires correction before shipping. These findings do not change the external prerequisites or manual acceptance gates recorded in the Phase 6 gate log.


## Corrective verification

- CR-01. The Office setting now has its own empty default, document and dataset serialization, API schema, generated types and separate UI selector. Both DOCX and PPTX Chrome tests first parse a document inheriting the old PDF model and observe zero vision requests. Selecting the Office model then reparsing produces exactly one request for the duplicate images. Both cases passed in 24.19 s on the rebuilt app and executor.
- WR-01. The executor checks total occurrence count and bytes across all blocks before captioning. The same 128-asset and 24 MiB ceilings apply.
- WR-02 through WR-04. The relay validates the approved model, provider, output, pricing and count limits explicitly, rejects malformed successes as HTTP 502, and syncs each reservation to an atomic retained copy while holding the ledger lock. Twelve local budget tests passed in 1.80 s, including four malformed-response fixtures.
- The full frontend suite passed 2,213 tests. The full Python unit run passed 2,865 with eight existing skips. The four additional malformed-response cases ran in the focused suite. CI passed all seven checks.
