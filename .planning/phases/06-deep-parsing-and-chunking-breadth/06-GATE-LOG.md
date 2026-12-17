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

## Remaining gates

- The Tencent LKEAP, SoMark, and OpenDataLoader endpoints are unconfigured. Phase 6 still needs the real provider and vision evidence required by plan 06-30. The earlier parser packet recorded nine submissions against eight approved. A new allowance is required before another live parser submission.
- The real SMTP reset gate needs an authenticated sender in local `docker/.env`. The stack currently delivers reset mail through Mailpit. [Blocker B-20](../../BLOCKERS.md#b-20-real-smtp-delivery-of-password-reset)
