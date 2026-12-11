---
phase: 06-deep-parsing-and-chunking-breadth
plan: "27"
subsystem: ocr-models
requirements-completed: []
completed: 2026-11-19
---

# Plan 06-27: Select PaddleOCR or Mistral OCR models

A workspace owner can save a PaddleOCR or Mistral OCR provider, pick an OCR model as the workspace default or per dataset, and choose `paddleocr` or `mistral` as the PDF parser. The worker then sends the whole PDF to that model once and indexes OCR-derived chunks. Against the real local stack, with deterministic test-only providers, the worker indexed `Lighthouse 52`, `Owner 73 keeps the light.` and the page-3 text, and the completion ledger records the selected OCR backend. **The live PaddleOCR/Mistral provider check is not claimed.** It stays open until the user supplies credentials and an approved probe budget (owned by 06-30, `live_model`).

`ocr` is model type bit 64, with its own default slot (`ocr_id`/`tenant_ocr_id`). Existing flags decode unchanged and 32 stays reserved. `PaddleOCR` and `Mistral` are OCR-only provider specs that require a key. Any address other than the documented default goes through the existing URL guard, with no internal-URL exception. The drivers are in `rag/llm/ocr_model.py`, `rag/parsers/backends/mistral.py` and `rag/parsers/backends/paddleocr.py`; `LLMBundle(..., "ocr").ocr_pdf` opens the sealed key in memory only. Mistral posts one base64 PDF to `/v1/ocr` with a pinned model id; a `latest` alias is refused before any request. PaddleOCR submits once to `/api/v2/ocr/jobs`, polls a locally built status path under a 120 s deadline with a cancel check, and fetches the provider-chosen result link only after the URL guard, without the key and without redirects. Pixel boxes are scaled to PDF points. Unknown labels, bad boxes and uncovered pages are refused, never repaired. Mistral returns no geometry, so its chunks carry no positions. A missing or other-provider model is a typed `model_unavailable` failure with no provider call and no DeepDoc fallback. All changed paths are in the [file inventory](06-27-FILES.txt).

## Deviations

- The later PaddleOCR result URL fix permits a private download only from the configured custom provider's own origin, with private provider URLs explicitly enabled. The URL guard still checks it, and the download carries no provider credential.
- OCR runs in the worker with the tenant's sealed key, not in DeepDoc as Docling and MinerU do, because DeepDoc holds no tenant credentials.
- No new settings: the 120 s deadline and 2 s poll are constants, so `common/settings.py` is unchanged.
- The PaddleOCR request/response field names follow the plan's research note; the pinned local reference was unavailable, so the live gate must confirm them.
- Three existing tests that listed six providers now list eight.
- The real-stack runs exposed three defects, fixed under test:
  1. Harness: `make_settings()` draws a fresh random key store per call, so the test read a sealed key back with a different key.
  2. Harness: the fake provider's request recorder drained multipart bodies before the PaddleOCR route parsed them.
  3. Product: the completion-ledger pattern in `rag/svr/progress.py` dropped `mistral` and `paddleocr`, the same class of defect plan 06-26 fixed for Docling and MinerU. A RED-then-GREEN unit regression covers it.

## Verification

The Docker host had been wiped (B-41). With the user's approval, core and DeepDoc were rebuilt on 2026-11-18 from pinned, approved sources. After a host reboot, the four infrastructure containers were restarted with their volumes intact. The app/worker image was rebuilt from current source; the new ledger pattern was confirmed inside both containers, and `scripts/wait_stack.sh` reported every service healthy before the real-stack runs.

| Tier | Result |
|---|---|
| Focused unit `test_phase6_27.py` | 48 passed in the November run (behavioural RED retained in `06-27-RED-EVIDENCE.txt`) |
| Full Python unit (`test/unit_test`, `scripts/ci/tests`) | 2,856 passed, 8 existing skips |
| Plan integration `test/integration/test_phase6_27.py` | 12/12 passed |
| Plan e2e `test_phase6_27_flow.py`, `e2e and not live_model` | 4/4 passed; 2 live cases deselected |
| Full integration tier | 1,003 passed / 6 failed (`06-27-INTEGRATION.log`). Five were reproduced on a clean `HEAD` worktree or are by-design refusals; the flaky nginx case passed 3/3 on rerun. All six are recorded in B-42. |
| Records (Phase 5 + 6) | 10 passed |
| Frontend (from the executor run; no frontend change since) | focused 49, full 2,206 in 114 files; `tsc -b` and production build clean |
| CI gates | 7/7 |

Zero external or paid calls were made, and no credential was written anywhere. The 9/8 external parser budget overrun from 06-26 is unchanged. R-258 records this slice as `accepted (auto, not user-reviewed)`. `REQUIREMENTS.md` is unchanged.

On December 12, the isolated staged source passed 105 Python checks covering OCR, result URLs, the model registry and Phase 6 records. It also passed 186 frontend unit checks for model settings, parser configuration and the models API client.

## Remaining human checks

- Live PaddleOCR and Mistral checks, with real credentials, endpoint and an approved probe budget (06-30).
- Restoring the BGE reranker, local ASR, MinerU and Docling assets before the 06-30 final gate (B-41).
- Phase 5 final acceptance and Phase 4 B-36 remain separate and open.
