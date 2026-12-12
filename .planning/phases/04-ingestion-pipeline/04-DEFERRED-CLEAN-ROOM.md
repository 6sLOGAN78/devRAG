---
phase: 04-ingestion-pipeline
item: clean-room exit gate (plan 04-35 task 3)
status: done
completed_on: 2026-12-12
deferred_on: 2026-10-19
deferred_by: user ("stop that check, make a doc so we can check later, and finish phase 4")
blocker: B-36
---

# Phase 4 deferred check: three clean-room runs

Three fresh clean-room runs passed on December 12, 2026. Each run reset the five authorized volumes, rebuilt the stack and passed all test tiers and the approved memory checks. The user had deferred the gate on October 19. [Gate log](04-35-GATE-LOG.md)

On December 11, 2026, the user authorized deletion without backup of the `devrag-stack` volumes during the three Phase 4 runs and approved a total OpenRouter ceiling of $1 for the Phase 4 verification. The project check verified that the containers belong to this checkout. The volumes cover MySQL, Elasticsearch, MinIO, Valkey and the TEI model cache. The current broad selection includes later phases. Use the historical 17 Phase 4 live cases and enforce the total budget across runs before resetting the project.

The first budgeted attempt removed the five approved volumes and rebuilt a healthy stack with DeepDoc and TEI. The test runner excludes `live_model` from the ordinary tiers and selects the historical Phase 4 live modules explicitly. Both configured models answered through the shared budget relay before the reset.

The fresh-stack unit tier flagged the Phase 3 blocker status and inherited DeepDoc profile in the OpenRouter preflight fixtures. On retry, 2,853 unit tests passed with eight skips, and all 1,012 local integration tests passed. The ordinary E2E tier stopped the retry with 998 passes and 16 failures. The failures reflected changes to parser support, OCR settings, document metadata and parser routes. The updated checks passed in a focused run on December 12 (211 passed, 18 deselected). The previous retry reached neither the serial tier nor the paid tier.

The next fresh stack reached health in 649 seconds. Its unit tier passed 2,853 tests with eight skips. The integration tier passed 1,011 of 1,012 tests. The live roll-up daemon could finish a fixture document before the test completed its own roll-up call. The fixture now holds the same Valkey lease as the daemon while it controls the transition. All 23 roll-up integration tests passed with the fix. This attempt stopped at integration, before paid requests.

The fresh rerun after the fixture fix reached health in 86 seconds. It passed 2,853 unit tests with eight skips, 1,012 local integration tests, 1,014 ordinary E2E tests, 13 serial E2E tests, all Go tiers, 2,212 frontend unit tests and all 17 budgeted Python checks against OpenRouter. The live frontend tier passed 57 tests and stopped on the four inspector checks during setup when DeepDoc returned unavailable. In a focused rerun, the inspector reached the UI and returned three valid boxes where the test expected one. The fixture now waits for the real page count and tests the bounds of every returned box. At that stop, the ledger contained 29 requests and $0.2136 reserved. The run is recorded in `ragflow-logs/phase4-clean-room/dec12-rerun.log`.

After that fix, all 57 local browser checks passed with one worker. Stack memory measured 3,670.0 MiB against the 3,891 MiB budget after the suites. The fresh sequence is recorded in `ragflow-logs/phase4-clean-room/after-inspector-fix.log`. The runner checks the local browser suites before the two OpenRouter suites.

The fresh run passed every test tier, including 57 local browser checks, 17 OpenRouter Python checks and four OpenRouter browser checks. Its original memory command stopped at 5,369.3 MiB against the aggregate 3,891 MiB check. The user approved applying that budget to the original Phase 4 services and enforcing the separate 3,072 MiB TEI and DeepDoc limits. Run 1 passed under that scope using the original captured sample. Phase 4 services used 2,548.9 MiB. TEI used 2,209.8 MiB and DeepDoc used 610.6 MiB. The recheck records the original sample and its checksum in `ragflow-logs/phase4-clean-room/run-1-memory-recheck.json`.

Runs 2 and 3 passed and are in `ragflow-logs/phase4-clean-room/remaining-runs.log`. The continuation exited 0. Run 2 recorded 2,589.7 MiB for Phase 4 and 4,781.5 MiB for the full stack. Run 3 recorded 2,418.5 MiB for Phase 4 and 4,003.7 MiB for the full stack. The scoped recorder retains the full total and checks each service's configured limit. The ledger ended at 107 requests and $0.7782 reserved.

The test-only runner lives at `ragflow-logs/phase4-clean-room/tools/clean-room.sh`. The run logs and `openrouter-reservations.jsonl` are in its parent directory. The relay records a conservative cost reservation before forwarding each request to OpenRouter. Its shared allocation is $0.95 within the user's $1 ceiling, including the $0.0254 reserved for preflight. The runner rebuilds the current app and DeepDoc images, provisions TEI from the pinned public model artifact and points the test stack at the relay through a Compose overlay.

## How to run it later

Start the budget relay with the existing ledger and verify the project owns all five authorized volumes. Run from this checkout's root:

```bash
CLEAN_ROOM_DEEPDOC=1 bash ragflow-logs/phase4-clean-room/tools/clean-room.sh --runs 3
```

- The host reported `vm.max_map_count=262144` on December 12. The live tier uses the OpenRouter key from local `docker/.env` through the relay.
- Pass condition: the log ends with `clean-room: 3 run(s) passed` and exit 0. Append that line to `04-35-GATE-LOG.md`.

## Attempts so far (2026-10-19)

| # | Got as far as | Result | Cause | Fix |
|---|---|---|---|---|
| 1 | `project-guard` | refused before touching anything | `devrag-stack-mailpit-1` came from an old checkout (`devRag_@`) | user approved `docker rm -f devrag-stack-mailpit-1` (no volume) |
| 2 | run 1, integration | 2 of 642 failed | two tests out of date after Phase 4 decisions: dataset test set unbuilt `book` method (D-27); executor memory test expected 768m, now 384m (R-188) | `d65664e` |
| 3 | run 1, integration | 1 of 642 failed | **real bug:** the roll-up finished a document and closed its log row in two separate commits; a reader could see Finished with log `running`, and a crash between them left the log `running` for ever | `2925739`, with a regression test |
| 4 | run 1, e2e | 1 of 662 failed | e2e twin of the out-of-date dataset test (`book`) | `4d651f6` |
| 5 | run 1, live-model | 16 setup errors | OpenRouter unreachable from the container (`provider_unreachable`, `ERROR_CONNECTION`); minutes later it answered and all 17 live tests passed | none needed (network) |
| 6 | run 1, early | stopped by the orchestrator | user asked to defer the gate | — |

Run 1 of attempt 5 passed every tier before the live one. In order: project guard, stop, preflight, rebuild, wait, unit 2055, integration 643, e2e 662, e2e-serial 13.

## Every tier checked once against the running stack

Run outside the clean room on 2026-10-19, against a stack rebuilt from the current tree:

| Tier | Result |
|---|---|
| Python unit | 2055 passed, 4 skipped |
| Python integration | 643 passed (inside attempt 5) |
| Python e2e, not serial | 662 passed |
| Python e2e, serial | 13 passed |
| Python live_model (real OpenRouter) | 17 passed. One live test was hardened first: the nearest-chunk helper asked kNN for k=3, which gives only 6 HNSW candidates; now k=32 (`ed9e383`) |
| Go race | passed |
| Go integration + e2e | passed (with `SERVICE_CONF`, `E2E_BASE_URL`, `MYSQL_ROOT_PASSWORD` set as `clean_room.sh` sets them) |
| Go manual, Go cgo | passed |
| Web unit (vitest) | 82 files, 1703 tests passed |
| Web live (vitest) | 14 files, 57 tests passed on rerun. One earlier run failed the Phase 3 Models page test 4 times right after heavy live provider use; it passed alone and in the full rerun (see "Known flaky" below) |
| CI gates (`scripts/ci/run_all.py`) | 7 of 7 |

## Known flaky or environment-dependent items

- **Live tier and network:** the live tier fails outright, not skipped (D-04), when OpenRouter cannot be reached. A failure there with `provider_unreachable` in the app log is the network, not the code.
- **Models page live test:** `web/src/pages/user-setting/model/models.live.test.ts` failed once right after the Python live tier had used the provider heavily, and passed twice afterwards. It is likely slow provider answers. Watch it in the gate.

## Requirements affected

The three-run gate completed the repeatability proof for TEST-11, E2E-05 and E2E-06. The verification and validation records reflect that result. [Verification](04-VERIFICATION.md) · [Validation](04-VALIDATION.md)
