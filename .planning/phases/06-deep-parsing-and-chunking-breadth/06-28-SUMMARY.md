---
phase: 06-deep-parsing-and-chunking-breadth
plan: "28"
subsystem: cloud-pdf-parsers
requirements-completed: []
completed: 2026-12-25
outcome: withdrawn
---

# Plan 06-28: Select Tencent ADP or SoMark parsing (withdrawn)

Both parsers were built and passed local tests ([checkpoint](06-28-CHECKPOINT.md)), but neither passed a real provider check. On 2026-12-25 the user asked to drop the Chinese cloud services and use only Mistral. Tencent, SoMark and hosted PaddleOCR were removed from the app, settings, screens and tests. R-259 lists what went with them.

## Live evidence

- SoMark: one real attempt with a 3-page PDF failed. The app reported `native_unavailable`. The cause was not investigated because the service was being removed. Whether SoMark received the file is not known. The run is recorded as one used submission.
- Tencent: never attempted; no credentials existed.
- PaddleOCR (plan 06-27): never attempted; no credentials existed.

## What this plan delivers now

Nothing user-facing. `test/unit_test/test_mistral_only_cloud_ocr.py` fails if a removed service returns to a shipped file.
