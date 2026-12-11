> Superseded 2026-11-19 by 06-27-SUMMARY.md: the real-stack tiers ran and passed.
# Plan 06-27 checkpoint (2026-11-18): Select PaddleOCR or Mistral OCR models

Status: code, unit, frontend and generated-output work complete; integration and browser e2e written but NOT run (no Docker stack). No SUMMARY written. Nothing staged or committed; REQUIREMENTS.md and ROADMAP untouched.

## Blocker

`docker info` shows 0 images, 0 containers and 0 volumes, and `scripts/wait_stack.sh` reports "no containers for project devrag-stack". The app, worker and DeepDoc images (`devrag-app:local`, `devrag-deepdoc:local`) and all infrastructure images (MySQL, Valkey, MinIO, Elasticsearch) are gone, so the plan's integration and e2e tiers cannot run. Rebuilding means pulling infrastructure images, reinstalling the locked Python/ONNX runtimes and re-downloading the approved models, on a host with about 25 GB free (86% used) and about 5 GB free RAM. I did not start that without consent.

## Done (with evidence)

- RED first: `06-27-RED-EVIDENCE.txt` (41 failed, 3 passed before any production code).
- Capability: `ocr` = bit 64 (asr 4, vision 8, rerank 16 decode unchanged, 32 reserved), `ocr` default slot, OpenAPI and TS types regenerated.
- Providers `PaddleOCR` and `Mistral` (OCR-only, key required) in `rag/llm/__init__.py`.
- `rag/llm/ocr_model.py` (shared guarded transport, pinned-model check, key scrubbing, deadline/cancel), `rag/parsers/backends/mistral.py` (`/v1/ocr`), `rag/parsers/backends/paddleocr.py` (`/api/v2/ocr/jobs` submit once, local status path, guarded keyless result fetch, pixel-to-point scaling, strict normalization).
- `LLMBundle(..., "ocr").ocr_pdf`, provider-save probe (one tiny PDF, no retry), `EmbedRunner.ocr_pdf`, `pipeline._ocr_model_id` (typed `model_unavailable`, no fallback), `pdf.parse` OCR route, DeepDoc `/v1/document/info` opt-in `page_sizes`, `parser_config.ocr_model`, document detail `ocr_model`.
- UI: provider setup and add-model for the two providers, OCR default selector, OCR parser choices plus OCR model selector in parse configuration, typed missing-model message, en/zh strings.
- Fake provider (test only) gained Mistral `/v1/ocr` and PaddleOCR job/result routes.
- Results: focused Python unit 46 passed; full Python unit 2,853 passed / 8 existing skips; focused frontend 49 and full frontend 2,206 passed (114 files); `tsc -b` and production `vite build` clean; CI gates 7/7; records tests 10 passed; R-258 appended.

## Remaining

1. Bring the stack up: `docker compose` project `devrag-stack` with the approved profiles; rebuild `devrag-app:local` and `devrag-deepdoc:local` from current source (DeepDoc changed: `deepdoc/pdf.py`, `deepdoc/pdf_service.py`; app/worker changed); then `scripts/wait_stack.sh`.
2. `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -m integration test/integration/test_phase6_27.py -q` (12 tests collect).
3. `UV_CACHE_DIR=/tmp/devrag-uv-cache uv run --no-sync python -m pytest -m 'e2e and not live_model' test/testcases/test_phase6_27_flow.py -q` (4 tests; the two `live_model` cases are deselected).
4. Fix whatever the real stack exposes (the integration and e2e files were authored without a run), then write `06-27-SUMMARY.md` and replace the "have NOT been run" wording in R-258 and `test_r258_keeps_the_live_ocr_provider_gate_open_and_claims_no_unrun_evidence`.
5. Live gate (06-30, `live_model`): real PaddleOCR and Mistral checks need user credentials, a configured endpoint and an approved probe budget. Not run. The 9/8 external parser budget overrun stands; no external submit was made.

## Decisions and deviations

- OCR runs in the worker (tenant sealed key), not DeepDoc: DeepDoc holds no tenant credentials. This differs from Docling/MinerU (operator env, DeepDoc-side).
- No new env knob: the 120 s job deadline and 2 s poll are constants in `rag/llm/ocr_model.py` (`common/settings.py` unchanged).
- Mistral returns no text geometry, so those chunks have no positions; none are invented.
- The PaddleOCR dialect (AI Studio job API shape) was written from the plan's research note; the pinned local reference was not available to compare, so the live gate must confirm field names.
- Existing tests that enumerated the six providers (`test_llm_registry.py`, `models-page.test.tsx`, `provider-dialogs.test.tsx`) were updated to the eight now offered.
