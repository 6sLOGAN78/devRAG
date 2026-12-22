# Plan 06-29 local verification and GSD gate checkpoint

December 11, 2026. OpenDataLoader and Figure captions have separate PDF parser selections. The OpenDataLoader adapter requests a selected page range from the hybrid converter, checks its nested JSON and coverage, and normalizes supported inline image bytes inside DeepDoc. The figure backend captions actual extracted source pixels using the configured workspace vision model. It preserves the figure bounding box and asset, gives the model bounded nearby text, rejects markup, and reuses a caption for duplicate image bytes within the same task.

The OpenDataLoader protocol target is 2.6.0. The payload test uses a synthesized response from the documented upstream shape. Provisioning the pinned runtime and capturing a response from that service remain open. Zero live provider submissions occurred in this session. [Upstream release](https://github.com/opendataloader-project/opendataloader-pdf/releases/tag/v2.6.0) · [Hybrid request and response implementation](https://github.com/opendataloader-project/opendataloader-pdf/blob/main/python/opendataloader-pdf/src/opendataloader_pdf/hybrid_server.py)

## Verification evidence

- The initial 06-29 tests failed on both named selections. The main Python set passed 244 tests with two gate-only skips. In-process integration passed four DeepDoc cases with real PDFs. The figure test linked the fixture caption to the original decoded pixels and the page 2 rectangle. The OpenDataLoader fixture returned nested page provenance and an inline PNG.
- Eighty-two focused frontend tests passed across parser settings, locale, preview and re-parse checks. TypeScript, Compose configuration and all seven CI gates passed.
- The Docker-enabled run below records browser selection for all four backends and a worker-to-index run for Figure captions. The external parser worker-to-index paths still need evidence from their configured services.
- The 06-30 traceability test found nine passing checks and one failure for the missing 06-28 and 06-29 summaries. The summaries and R-259 through R-261 require the remaining execution evidence.

## Cross-phase gates

- Phase 2 passed the headed visual and keyboard review in both themes. The user accepted the Chinese copy and approved the recipient for the real SMTP reset test. The external SMTP sender remains unconfigured.
- Phase 3 passed headed checks for file drops and focus restoration after upload, settings and delete dialogs. The visual and keyboard review passed in both themes, and the user accepted the Chinese copy.
- Phase 4 user decisions for the 20,000-page cap, shared text-block highlights and Chinese copy are recorded. Page 1 and page 13 visual alignment passed in fresh Chrome screenshots. All three clean-room runs passed on December 12 with $0.7782 reserved against the $1 OpenRouter ceiling.
- Phase 5 is passed. The user accepted the cited-answer experience and its two validation exceptions on December 11. Local TEI is healthy again and its retrieval test passed. B-41 still tracks provider prerequisites and the remaining optional parser assets.
- Phase 6 needs the pinned OpenDataLoader service response and an approved live packet. The previous parser packet recorded 9 submissions against 8 approved. Required live fixtures include the OCR/cloud parsers and the vision model. Run only the selected, budgeted checks and retain the actual counts and provider results.

The Chinese source review corrected terminology and ambiguous copy around account creation, team membership, default models, re-parsing and the inspector’s missing-highlight state. Headed Chrome rendered representative Phase 2–4 pages in Chinese, including the Phase 4 re-parse, chunking, parsing details, inspector, editor and viewer. The user accepted the Chinese copy for all three phases on December 11, 2026.

## Docker-enabled verification

The core stack was rebuilt and reached healthy status. Python passed 2,832 unit tests with eight skips. The Go unit, race and DAO integration suites passed. The Go integration run uses MySQL and Valkey on their published local ports and derives both expected schema counts from the committed schema. All seven targeted B-42 MySQL, executor and Nginx regressions passed. Eight core browser and API smoke checks passed, including authentication, password reset through Mailpit and file drop on the dataset page.

DeepDoc started successfully from an image rebuilt with all 39 hash-locked wheels and the existing verified model snapshots. Ten browser tests passed with two live provider cases deselected, including the four saved parser selections, OCR with local provider doubles, and a Figure captions journey that indexed the expected fixture text, preserved its page 2 position and returned the owned PNG asset. All 16 focused parser integrations passed on a serial rerun. Three OCR integrations received native-service failures during the earlier concurrent browser run. The two Phase 4 screenshots passed visual review and are saved under `ragflow-logs/gsd-resume-shots/`.

The Phase 3 folder-only drop now leaves the upload dialog closed. After deleting the last document, focus moves to the dataset title. Both regressions passed in Vitest and headed Chrome on the rebuilt app. Chrome also passed the ordinary file drop, workspace deep link and sign-out regressions. The full frontend suite passed 2,212 tests. The Phase 4 records and traceability gate passed 11 tests. All seven CI gates passed. The Phase 6 strict traceability check passed nine tests and failed on the two outstanding plan summaries.

All 1,012 non-live Python integration cases passed across three runs. The wider run passed 989 cases and hit eight setup errors while TEI was unavailable. The serial suite passed all 15 cases. The approved TEI image and BGE revision `2cfc18c9415c912f9d8155881c133215df768a70` were restored, and the active ONNX weight matched SHA-256 `15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b`. All eight TEI integrations and the stack-level retrieval journey then passed in the focused rerun. The Docker stack, including DeepDoc and TEI, is healthy. No live provider calls occurred.

External SMTP receipt is the remaining manual check in Phases 2–4. The Phase 4 clean-room repeat passed on December 12.

## December 20 resume

Real PDF figure captioning passed with the annotated orchard harvest of 9100 kg, original page 2 geometry and owned PNG. Real standalone picture and DOCX captioning also passed. The executor now supports opt-in captioning of extracted DOCX/PPTX figures with a dedicated `office_image_model` setting. OpenDataLoader 2.6.0 has a resolved CPU candidate dependency set, but no configured real service or audited model runtime. See [gate evidence](06-GATE-LOG.md); the plan remains open for the real OpenDataLoader fixture.

### December 20 OpenDataLoader verification and disk recovery

Docker reclaimed 10.85 GB of unused build cache. Container IDs, tagged images and volume names matched across cleanup. Free disk rose from 5.12 GiB to 16.16 GiB before acquisition and settled near 14 GiB with the pinned runtime retained. The [approved one-page OpenDataLoader trial](06-29-ODL-VERIFICATION.md) passed. The retained response passed the DeepDoc regression and a separate Chrome-to-index replay. Normal Compose settings were restored. All nine services were healthy, 45 focused checks passed in 28.31 s, and CI passed 7/7. The allowance now records 2/6 parser submissions, with $0 incremental spend. The real cloud services and the live application journey remain open. No further OpenDataLoader conversion is covered by this single-test approval.
