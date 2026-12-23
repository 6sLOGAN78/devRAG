# Audit report, 2026-12-22 (fixes finished 2026-12-23)

Scope: Phase 5 chat backend (R1), Phase 6 parsers (R2), Phase 6 API and infrastructure (R3), web app (R4) and test integrity (R5).
The five review files in this folder hold the evidence. This file records what was fixed, what was not, and what was tested.

## Fixed

| Area | Findings | Result |
|---|---|---|
| Chat | R1 H-01, M-01, M-02, M-03, L-01, L-02 | Stop or disconnect during retrieval releases the conversation. Oversized citation numbers no longer crash a turn. If no retrieved text fits the context, the configured empty response is used instead of an ungrounded answer. Base-URL DNS checks run off the event loop with a 5 s limit that refuses the call. |
| Parsers | R2 CR-01 to CR-05, WR-01, WR-04 to WR-06, WR-08, WR-09; WR-07 in part | XLSX and EPUB input limits apply before memory is spent. PaddleOCR receives and bills only the task's pages. HTML and email text outside block tags is kept. Figure layout works on pages without figures. Decision R-268. |
| API | R3 CR-01 to CR-03, WR-01, WR-03 | Metadata batches need rights on every document. API tokens are not raised to their owner's role for dataset jobs. RAPTOR summaries go when a source goes. Partial index writes are reported as failures. Decisions R-265 to R-267. |
| Web | R4 CR-01, WR-02, WR-03; WR-01 by a higher cap | Citations link in any Markdown. Streaming re-renders only the current message. The final-frame limit is 32 MB. |

R3 CR-03 also said RAPTOR rows could be edited through the chunk route. That did not reproduce (the route already returned 404); a guard test was added.

R1 M-04 (assistants bound to datasets on different embedding models) was fixed after the audit run, on the user's request: decision R-269. Related suites were rerun; the full integration and browser suite was not.

R3 WR-04 and WR-05 (paid services used without a choice) were also fixed later, on the user's request. A picture is captioned only when a vision model is chosen for it (R-270). TCADP and SoMark are off for every workspace the operator has not listed (R-271); a listed workspace still has no page or spend cap.

Found while testing the merged result, and fixed: figure captions accepted `<svg/onload=...>` (12118ce), and a dropped citation marker left a trailing space (47cc445).

## Not fixed: known defects and limits

- **R3 WR-02:** a metadata, tag or PageRank change that stops partway leaves the index and MySQL out of step. The failure is reported but not repaired.
- **R2 WR-02, WR-03:** Manual, Book, Paper and Q&A pieces carry the position of the whole section, so source highlights are too wide.
- **R2 WR-07, remainder:** stopping a parse does not interrupt Docling, MinerU or OpenDataLoader, and their response headers are bounded per read, not in total.
- **R1 M-02, remainder:** many slow hostnames in one workspace can delay others that use custom model URLs; they get an error after 5 s. A per-workspace limit is the next step.
- **R4 WR-01, remainder:** page positions on summary citations have no server-side cap, so an extreme answer could still pass 32 MB.
- **R1 L-03 to L-06**, and the Info items in R2, R3 and R4.

## Test and gate integrity (R5)

The test suite was not weakened. The Phase 4 exit gate is weaker evidence than its headline says: the memory budget was re-scoped after run 1 failed it, and the three passes came from two invocations of an uncommitted runner. This is now recorded in R-262 and R-263, and the local 768m worker limit in R-264. The gate has not been rerun with the committed `scripts/clean_room.sh`. The committed worker default is still 384m, against a measured 382.6 MiB peak in Phase 6.

## Tests

Run on December 23 against the rebuilt images. Paid live-model tests were not run.

| Suite | Result |
|---|---|
| Python unit | 2,988 passed, 8 skipped |
| CI gates | 7 of 7 |
| Go | 10 packages pass |
| Web unit and typecheck | 2,238 passed, clean |
| Integration and browser | 2,024 tests. Four parallel workers: 1,997 passed, 27 failed; 9 of the passing tests then errored in cleanup. Every failed or errored test passes when rerun one at a time. |
| Serial (outages, recovery, worker memory) | 28 passed |

There is no single fully green run of the integration and browser suite. Of the 36 problems, 34 came from running in parallel: DeepDoc
accepts one job at a time and answered "busy", and account cleanup deadlocked in MySQL. The other two were a permission test that still
expected the behaviour R3 CR-01 removed (47ab1d4) and the trailing-space bug (47cc445). After 47cc445 only the four chat browser tests and
the web suite were rerun on the final image; that commit changes web rendering only.

DeepDoc tests should not run on parallel workers. The app image is built by the compose `init` service: `docker compose build app` does nothing and exits 0.
