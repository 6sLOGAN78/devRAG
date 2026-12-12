# 04-35 gate log

Append-only record. No secrets, only PASS/FAIL lines and figures.

- Pre-gate checks, all PASS: `scripts/ci/run_all.py` 7 of 7; `run_tests.py -m unit` 2055 passed, 4 skipped in 61 s; web unit project 82 files, 1703 tests in 45 s; `PHASE4_GATE=1` traceability 6 passed.
- Executor memory (R-188): peak 127 MiB sampled and 193 MiB cgroup high-water mark at 768m; after the limit change to 384m, 161 MiB sampled and 201 MiB cgroup mark; OOMKilled false; stack total measured 2078 MiB of the 3891 MiB budget; host available RAM 7743 MiB, free disk 17 GB, `vm.max_map_count` 65530.
- GATE ATTEMPT 1 (`PREFLIGHT_ALLOW_LOW_MAP_COUNT=1 LIVE_BASE_URL=http://127.0.0.1:8088 scripts/clean_room.sh --runs 3`) REFUSED at step `project-guard` before anything was stopped or removed:
  `FAIL project name collision: 8 container(s) of project 'devrag-stack' belong to another checkout: /home/logan78/desktop x/devRag_@/docker`.
  Cause: the `mailpit` container carries the compose working-dir label `/home/logan78/desktop x/devRag_@/docker` (seven other containers carry `/home/logan78/desktop x/devRAG/docker`). The guard is working as designed (B-05) and was not bypassed; no container or volume was touched by hand.
- Required from the user: remove the stray container yourself, then restart the gate from run 1:
  `docker rm -f devrag-stack-mailpit-1` (it holds no volume), then
  `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1 LIVE_BASE_URL=http://127.0.0.1:8088 scripts/clean_room.sh --runs 3`.
  Alternatively recreate it from this checkout with
  `docker compose -p devrag-stack --env-file docker/.env -f docker/docker-compose.yml -f docker/docker-compose.dev.yml --profile cpu --profile elasticsearch --profile mail up -d --force-recreate --no-deps mailpit`.
- The three clean-room runs have NOT been done. `clean-room: 3 run(s) passed` does not appear in this log.
- Stack after the refusal: all services healthy (nothing was stopped).
- 2026-10-19, orchestrator: user approved `docker rm -f devrag-stack-mailpit-1`; done (no volume).
- GATE ATTEMPT 2: run 1 FAIL integration (2 out-of-date tests; fixed in `d65664e`).
- GATE ATTEMPT 3: run 1 FAIL integration (roll-up finished a document and closed its log row in two commits; real bug fixed in `2925739` with a regression test).
- GATE ATTEMPT 4: run 1 FAIL e2e (out-of-date dataset update e2e; fixed in `4d651f6`).
- Pre-check of every remaining tier against the running stack: all PASS (e2e 662, e2e-serial 13, live_model 17 after `ed9e383`, Go race/integration+e2e/manual/cgo, vitest unit 1703, vitest live 57).
- GATE ATTEMPT 5: run 1 PASS project-guard, stop, preflight, up, wait_stack, unit (2055), integration (643), e2e (662), e2e-serial (13); FAIL live-model: OpenRouter unreachable from the container (`provider_unreachable`, `ERROR_CONNECTION`). Live tier rerun minutes later: 17 passed.
- GATE ATTEMPT 6: started, then stopped at the user's request. The gate is DEFERRED; see `04-DEFERRED-CLEAN-ROOM.md`. `clean-room: 3 run(s) passed` still does not appear in this log.

## December 12, 2026 clean-room runs

The user authorized the five `devrag-stack` volume resets and a $1 OpenRouter ceiling. The 3,891 MiB memory cap applies to Phase 4 services. TEI and DeepDoc each retain a 3,072 MiB cap. The full-stack total is recorded for each run.

| Run | Result | Phase 4 MiB | DeepDoc MiB | TEI MiB | Full stack MiB |
|---|---|---:|---:|---:|---:|
| 1 | PASS using the original memory sample and confirmed scope | 2,548.9 | 610.6 | 2,209.8 | 5,369.3 |
| 2 | PASS | 2,589.7 | 606.6 | 1,585.2 | 4,781.5 |
| 3 | PASS | 2,418.5 | 502.8 | 1,082.4 | 4,003.7 |

Run 1 passed 2,853 Python unit tests with eight skips, 1,012 local integration tests, 1,014 ordinary E2E tests, 13 serial E2E tests and 17 live Python checks. Runs 2 and 3 repeated those results and passed two additional memory-budget unit checks. All three runs passed the Go tiers, 2,212 frontend unit tests, 57 local browser checks and four live provider browser checks. Runs 2 and 3 finished in 2,962 and 2,963 seconds. The continuation exited 0 with `clean-room: runs 2 through 3 passed`. The original run 1 memory result and scope recheck are retained together. [Run evidence](04-DEFERRED-CLEAN-ROOM.md)

**Result:** Three fresh clean-room runs passed. The shared ledger recorded 107 requests with $0.7782 in conservative reservations, below the approved $1 ceiling. The app and worker returned to their regular Compose configuration after testing.
