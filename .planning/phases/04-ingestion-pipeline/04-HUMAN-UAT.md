---
status: complete
phase: 04-ingestion-pipeline
source: [04-35-PLAN.md, 04-VALIDATION.md]
started: 2026-10-19
updated: 2026-12-11
---

## Current Test

All checks in this file passed. The clean-room gate also passed on December 12. [Gate log](04-35-GATE-LOG.md)

## Tests

### 1. Box alignment on the chunk inspector page image (UI-16)
expected: Open the chunk inspector of the 13-page PDF. On page 1 and on page 13 the highlighted rectangle sits on the text of the selected chunk. Tests only prove the box lies inside the image and that the page is right. Known limit (R-190): chunks cut from one text block share the block's rectangle, so two neighbouring chunks may show the same box.
evidence: On December 11, real Chrome parsed the 13-page PDF and captured both page images. The screenshot review found that chunk 1 highlights lines 1–3 on page 1 and chunk 25 highlights lines 1–3 on page 13. Screenshots are under `ragflow-logs/gsd-resume-shots/`.
result: pass
verified_by: assistant visual review

### 2. Chinese draft copy review (B-18, B-35)
expected: A Chinese reader confirms that every file under `web/src/locales/areas/zh/` added in Phase 4 reads correctly: chunking, details, editor, failures, inspector, parsing and viewer.
evidence: December 11 assistant source review corrected the re-parse confirmation and the inspector message for chunks without a highlight. Headed Chrome rendered the Chinese re-parse, chunking, parsing details, chunk inspector, editor and document viewer screens. Screenshots are under `ragflow-logs/gsd-resume-shots/`.
result: pass
verified_by: user
response: "Accept Chinese copy for Phases 2–4."

### 3. PDF page cap (B-34)
expected: The user confirms 20,000 pages as the PDF cap or names another number (R-189).
result: pass
verified_by: user
response: "Accept both current behaviors"

### 4. Shared bounding box for chunks split from one text block (R-190)
expected: The user accepts a shared text-block rectangle for chunks split from the same PDF text block.
result: pass
verified_by: user
response: "Accept both current behaviors"

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0
blocked: 0

## Gaps
