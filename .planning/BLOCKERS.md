# BLOCKERS

Convention (D-27): anything that cannot be implemented or verified in this environment is recorded here. It is never faked, stubbed or silently skipped.

Each entry has: ID `B-NN`, Title, Status (`open` | `mitigated` | `closed`), Affects (requirement IDs or phase), Evidence, Needed from user, Workaround in repo.

## B-01 `docs/apikey llm.md` unreviewed and uncommitted
- Status: closed
- Affects: R-49, Phase 3+ (LLM layer)
- Evidence: file is off-limits to agents and may contain credential material; it is neither read nor relied on.
- Needed from user: review the file and say which parts, if any, are requirements.
- Workaround in repo: listed in `.gitignore`; `docs/` is never staged wholesale.
- Closed 2026-10-07: the user reviewed the file, confirmed it holds no credentials and released it for reading and publishing. A scan of all 228 files under `docs/` found no key-shaped strings other than truncated illustrative examples in `docs/apis.md`. `docs/` is now tracked and pushed. Follow-up for planning (not a blocker): the file's token-format and usage-tracking content was not available to Phase 1 research; see R-49.

## B-02 `vm.max_map_count` is 65530
- Status: open
- Affects: DEPLOY (Elasticsearch), Phase 1 preflight
- Evidence: Elasticsearch wants 262144; changing it needs sudo, which agents do not use. Single-node ES started at 65530 with a WARN.
- Needed from user: `sudo sysctl -w vm.max_map_count=262144` if desired.
- Workaround in repo: preflight fails by default; `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1` records an override.
- Update 2026-10-06 (plan 01-15): still 65530. The phase-exit gate ran with `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1` on all three runs (recorded in `ragflow-logs/preflight-overrides.log`); Elasticsearch reached healthy each time.
- Update 2026-10-08 (plan 02-26): still 65530 (measured). The Phase 2 exit gate ran with `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1` on all three runs; the override was recorded each time in `ragflow-logs/preflight-overrides.log`; Elasticsearch reached healthy each time (35, 37 and 44 s).
- Update 2026-10-10 (plan 03-28): the summaries of Phase 3 plans 03-03, 03-12, 03-13, 03-14, 03-22 and 03-26 record the same reset (the value returns to 65530 after a host restart), so every `make up` on this host needs `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1`; see B-33 for the other host overrides.

## B-03 Disk space
- Status: open
- Affects: phase-exit gate (plan 01-15), Phase 3+ downloads
- Evidence: 4.2 GB free on / as measured at revision time (an earlier estimate of 5.5 GB was wrong). After .venv, node_modules, Go module cache and the image build only about 1.5 to 2 GB is expected to remain. The three clean-room runs in plan 01-15 MAY REQUIRE THE USER TO FREE DISK, and Phase 3+ model and ONNX downloads will not fit.
- Needed from user: freeing disk is the user's action; no plan frees it.
- Workaround in repo: `PREFLIGHT_ALLOW_LOW_DISK=1` is a recorded override. Nothing is pruned or deleted automatically.
- Update 2026-10-06 (plan 01-15): free space on / changed several times during the phase for reasons outside this project (4.2 GB, then about 23 GB, then 4.6 GB, then about 9 GB). Measured 9 GB free before the gate and 9G after each of the three clean-room runs; the disk override was NOT used. This project accounts for roughly 1.5 GB of working files plus about 1.7 GB of Docker images. Still open: free space on this host is not stable, and Phase 3+ model downloads need headroom that is not guaranteed.

## B-04 No GPU
- Status: open
- Affects: DEPLOY-06
- Evidence: host has no NVIDIA GPU; the `gpu` compose profile cannot be verified.
- Needed from user: a GPU host for verification.
- Workaround in repo: profile authored but unverified.

## B-05 Earlier compose projects present
- Status: mitigated
- Affects: Phase 1 deployment
- Evidence: stopped compose project `devrag` and project `docker` volumes from earlier attempts exist.
- Needed from user: decide whether to remove them; they are not ours to delete.
- Workaround in repo: do not remove; the new project name is `devrag-stack`.
- Update 2026-10-06 (plan 01-15): after three `down -v` cycles of `devrag-stack`, the 16 non-`devrag-stack` containers and 13 non-`devrag-stack` volumes matched a snapshot taken before the gate (diff empty); project `devrag` still has 6 containers.

## B-06 CI workflow not runnable here
- Status: closed
- Affects: TEST (CI)
- Evidence: no git remote, so `.github/workflows/ci.yml` cannot execute.
- Needed from user: push to a remote with Actions enabled.
- Workaround in repo: workflow authored; it calls the same `make ci` target that runs locally.
- Update 2026-10-07 (plan 01-23): `ci.yml` now sets up Go from `go.mod`, Node 22 and runs `npm ci`, with `contents: read` permissions. It has still never run on GitHub; status stays open.
- Closed 2026-10-07: pushed to `6sLOGAN78/devrag-mvp` (user asked for `master` to be replaced; old history kept at branch `archive/mvp-master`, commit `3fe760d`). Workflow run 37517324018 on commit `184e262` passed (job `guardrails`, 1m52s). Follow-up, not blocking: the pinned action versions target the deprecated Node 20 runtime, and `ubuntu-latest` changes to Ubuntu 26 from 2026-10-19.

## B-07 Go run modes
- Status: open
- Affects: API-12, Phase 8 and v2
- Evidence: `--admin` (Phase 8), `--ingestor` and `--syncer` (v2 mirrors per D-01) are not built.
- Needed from user: none unless scope changes.
- Workaround in repo: these modes refuse with non-zero exit naming this entry. API-12 complete with blocker.

## B-08 Python boot items
- Status: open
- Affects: API-13 (plugin load, background daemons)
- Evidence: the superuser init part is delivered by plan 02-19 (2026-10-07): `ensure_superuser` startup hook, idempotent and race-safe seed, one transaction for user, tenant and owner row, pbkdf2 hash, nothing created unless SUPERUSER_EMAIL and SUPERUSER_PASSWORD are both set. Observed live: 9 integration tests on MySQL, and the cross-stack e2e (seeded superuser logs in through Go, token accepted by Python). Still absent: plugin load (Phase 7) and background daemons (Phase 4).
- Needed from user: none.
- Workaround in repo: boot logger, DB verify (no DDL), the superuser hook, hooks and serve are real and tested in order. The two missing items are deliberately not stubbed: `register_startup_hook` is the extension point for them. API-13 complete with blocker.

## B-09 Real model source for Phase 3+
- Status: closed
- Affects: R-50, D-31, Core Value verification
- Evidence: no API key was configured when this was opened; host `ollama` binary exists with no models pulled.
- Needed from user: an OpenAI-compatible key, or approval to pull one small chat and one small embedding model.
- Workaround in repo: Ollama service in compose with one small chat and one small embedding model unless a key is supplied.
- Closed 2026-10-10 (plan 03-28): OpenRouter serves chat and embeddings on one key (D-01, D-06); the live tier (plan 03-27, `live_model` marker and `live-model` gate step) runs it; live Ollama and the other providers are deferred (D-03). Plan 03-27 observed `meta-llama/llama-3.1-8b-instruct` and `baai/bge-m3` working with 1024 embedding dimensions, and a bad key refused as 400 `provider_refused`. The key stays in the git-ignored `docker/.env`; see R-147. Not run yet: the full `clean_room.sh` gate with the live step (plan 03-29).

## B-10 TLS only verified with a self-signed certificate
- Status: open
- Affects: DEPLOY-12 (Phase 8)
- Evidence: no real certificate or domain available.
- Needed from user: real certificate for production.
- Workaround in repo: self-signed certificate under ignored `docker/nginx/certs/`.

## B-11 `cgo` Go test tier is a mechanism proof only
- Status: open
- Affects: TEST-04
- Evidence: no native parsers exist yet to exercise cgo.
- Needed from user: none.
- Workaround in repo: tier runs a minimal cgo proof; real coverage lands with native parsers.

## B-12 MySQL 8.4 LTS upgrade needs approval
- Status: open
- Affects: R-42, D-17
- Evidence: `mysql:8.0.40` has had no security patches since 2026-04-30; docs pin it.
- Needed from user: approval to move to `mysql:8.4`, after which auth-plugin behaviour with PyMySQL and go-sql-driver must be verified.
- Workaround in repo: image is parameterised as `MYSQL_IMAGE`, default is the docs pin.

## B-13 numpy-whitelist gadget regression test skipped (numpy not installed)
- Status: open
- Affects: SEC-05 (R-38), plan 01-03
- Evidence: `test/unit_test/test_unpickle.py::test_numpy_allow_list_unpickler_is_bypassable` skips because numpy is not in the user-approved Phase 1 package set, so the gadget demonstration has never run here. The gate and production-tree tests do run.
- Needed from user: none; the test activates once numpy is installed by a later plan (DeepDoc).
- Workaround in repo: `check_pickle.py` rejects all unpickling in production trees regardless.

## B-14 Phase-exit gate needs 4 GB of available RAM
- Status: open
- Affects: `scripts/clean_room.sh` / `scripts/preflight.sh` on this host
- Evidence: 2026-10-06, with the stack stopped only 2763 MB was available (other programs held about 10.7 GB of 15.7 GB) against `PREFLIGHT_MIN_RAM_MB=4096`. The user freed memory; the gate then ran with 5.2 to 6.9 GB available. The threshold was not lowered.
- Needed from user: close other workloads before running the gate on this machine.
- Workaround in repo: none applied; `PREFLIGHT_MIN_RAM_MB` exists but was left at its default.
- Update 2026-10-07 (plan 01-24): gap-closure gate ran with 6513 to 7246 MB available before start (stack stopped); threshold unchanged at 4096 MB; no user action was needed this time.

## B-15 Deferred Phase 1 review findings
- Status: mitigated
- Affects: Phase 2 planning (health probes, Go schema verification, dev proxy, secret scanning)
- Evidence: `01-REVIEW.md` findings not fixed by gap plans 01-16..01-24. Every other warning (WR-01..05, WR-07..09, WR-11..19, WR-21, WR-22) and CR-01 was fixed and covered by tests.

| Finding | Reason deferred | Lands |
|---|---|---|
| WR-06 health routes open four fresh backend connections per request | Needs a single-flight cached probe layer on the application pool; no Phase 1 must-have fails | Closed by plan 02-02 (single-flight cached probes, pool read/write timeouts); confirmed by the plan 02-26 gate (dependency-outage tests in the e2e serial tier passed in all three runs) |
| WR-10 Go schema verify compares type families only | Needs a full comparison against `conf/schema.json`; the claim is narrowed by R-86 meanwhile | Closed by plan 02-07 (full column, primary-key and index comparison; a live scratch-database test detects three same-family drifts and the real schema verifies clean, 38 tables); `--migrate` verification is also exercised by the Go integration tier of the plan 02-26 gate |
| WR-20 Vite dev proxy misses Go exact paths that carry a query string | Dev server only; no Phase 1 Go exact route is called with a query string; production Nginx is correct | Fixed by plan 02-27 (exact keys are now `^escaped-path(\?.*)?$`, built in `web/src/lib/vite-proxy.ts`; `web/src/vite-proxy.test.ts` covers every generated exact route and failed 13 of 16 on the old keys). Not re-verified against a running dev server (none started), so the closure rests on the unit test only. The generated route JSON is unchanged, so the drift gate is unaffected. Closed by plan 02-26 on that evidence |
| WR-23 `check_secrets` blind spots | Tightening needs false-positive triage across env examples and fixtures; no real secret is committed | Closed by plan 02-02 (unquoted, Go `:=` and token-named secrets now detected); `check_secrets` is part of `make ci` and passed 7/7 after the plan 02-26 gate |
| IN-01..IN-18 | Informational; out of scope for gap closure | Rolling backlog |

Also this phase: WR-16, WR-19, WR-26 (plan 02-02) and CR-02, WR-04, WR-24 (plan 02-01) are closed by their plans; WR-25 is subsumed by plans 02-10 and 02-14 (default-deny gate and route enumeration). CR-02, WR-04, WR-16, WR-19, WR-24, WR-25 and WR-26 are recorded closed by plan 02-26 against the evidence in those SUMMARY files and the green gate.

- Update 2026-10-08 (plan 02-26): WR-06, WR-10, WR-20 and WR-23 are closed (rows above); every WR finding and both CR findings of `01-REVIEW.md` are now closed. Only the informational items IN-01..IN-18 remain, as a rolling backlog with no owner action.
- Needed from user: nothing.
- Workaround in repo: none.

## B-16 Host port 8080 taken by another project
- Status: mitigated
- Affects: dev stack and exit gate on this host
- Evidence: 2026-10-07, container `compose-gateway-1` (compose project `compose`, not ours, untouched) published 8080; preflight failed on the port before any teardown.
- Needed from user: none; the user chose to move devRag to another port.
- Workaround in repo: `SVR_WEB_HTTP_PORT=8088` in the git-ignored `docker/.env` (R-87); `clean_room.sh` now derives `E2E_BASE_URL`, `MANUAL_BASE_URL` and `LIVE_BASE_URL` from that value.

## B-17 Per-IP rate limits are effectively global behind Docker's port proxy
- Status: decided, implementation pending (deployment work)
- Affects: AUTH-01, AUTH-05, AUTH-16 (registration, login and OTP rate limits), production deployment
- Evidence: found in plan 02-09 (2026-10-07). Go takes the client address from `X-Real-IP`, which Nginx sets to `$remote_addr` and Go trusts only from a loopback peer (R-114). With the app container's port published through Docker, Nginx sees the Docker gateway address for every external client, so all clients share one per-IP bucket: the per-IP limits (registration 10/hour, login 30 per 15 min, OTP 20/hour by default) apply to everyone combined, and one abusive client can exhaust them for all. Per-email limits are unaffected. A second observation from the same plan: the per-email login lock also rejects the correct password until the window ends.
- Needed from user: a decision on how the real client address reaches the container in production (for example host networking, a trusted upstream proxy with `real_ip_header` and a configured trusted range, or accepting global limits and sizing them accordingly), and whether the correct password should bypass the per-email lock.
- Workaround in repo: none. Limits are configurable (R-112); the dev stack raises the per-IP values so the test suites can run.
- Backend review addition (WR-02, 2026-10-08, behaviour NOT changed, still waiting for the user): the per-account failure lock (5 failures per 15 minutes, R-94) answers 429 even for the correct password, so anyone who knows an email can keep that person locked out of login with five wrong guesses per window from a single IP (the same holds for the password change, key `pwchange:user:<id>`). Since fix CR-01 the lock is keyed on the account, so no spelling of the address escapes or multiplies it. Options for the user: (a) keep it (simple, strongest against password guessing, but a targeted denial of service); (b) block on (account, client IP) and keep a much higher account-only threshold that only raises an alert or a challenge, which needs a working per-IP signal and therefore the B-17 answer first, because behind the Docker proxy every client shares one IP and (b) degrades to (a); (c) progressive delay instead of a hard refusal; (d) let the correct password through while the lock is on (stops the lockout, but every guess then still has to be checked, so the lock no longer limits guessing speed). Recommendation: decide B-17's client-address question first, then choose (b); until then (a) stays and the dev numbers are unchanged. A related residual of the same kind: five wrong codes destroy a victim's current reset code (D-06), a recovery denial of service; a per-IP limiter on the verify step would bound it and needs the same per-IP signal.
- 2026-10-08: decided under user delegation (R-135): the per-email lock stays and a password reset is the owner's way out; the client address will come from a configured trusted proxy range, to be implemented with the deployment work. Until then per-IP limits are shared behind Docker's port proxy.

## B-18 Interface languages es, fr and ja are not shipped (UI-42)
- Status: open
- Affects: UI-42 (partly delivered; left unticked in REQUIREMENTS.md)
- Evidence: Phase 2 ships en and zh with a test that both locale files hold the same keys (plans 02-11, 02-27; R-98, D-23). Spanish, French and Japanese are deferred because nobody here can review them.
- Needed from user: reviewers or an approved source for es, fr and ja copy; then a planner adds a locale file per language (the parity test already covers any language listed).
- Workaround in repo: the language switch offers en and zh only; an unsupported browser language falls back to en.

## B-19 Beta token proven on a test-registered route only (AUTH-23)
- Status: open
- Affects: AUTH-23 (recorded complete with blocker), Phase 8 (bot, search-bot and MCP routes)
- Evidence: the beta credential is resolved by both gates per route policy and tested on routes registered by the tests (Go `httptest` and live through Nginx under `/api/v1/searchbots/`; Python test blueprint). The real handlers do not exist yet.
- Needed from user: none. The Phase 8 planner must add a live check of the beta token on each real route.
- Workaround in repo: none needed; the middleware is not stubbed, only its consumers are absent.

## B-20 Real SMTP delivery of password reset
- Status: open
- Affects: AUTH-16..18 and the real SMTP row in `02-VALIDATION.md`.
- Evidence: the reset flow passed end to end through Mailpit. The user confirmed the recipient on December 11, 2026. The local configuration points to Mailpit and lacks authenticated external SMTP credentials. The user accepted the Chinese copy for Phases 2–4.
- Needed: access to an authorized SMTP sender. Receipt and acceptance of the test code will be verified after configuration.

## B-21 API tokens are stored in plaintext (BILL-01)
- Status: open
- Affects: AUTH-19..22 storage, BILL-01 (Phase 8, hash-plus-prefix API keys)
- Evidence: the documented `api_token` table holds the token itself and the gate looks it up by exact match (D-12, plan 02-20, T-02-97 accepted). The token page masks values and the logs never carry them (plan 02-25), but a database read exposes every live token.
- Needed from user: none now; Phase 8 BILL-01 replaces storage with a hash plus a visible prefix.
- Workaround in repo: exact BINARY matching, owner-only management, per-tenant cap and a creation rate limit.

## B-22 Tenant filtering and permission enforcement cover only the routes that exist (TEN-01, TEN-05)
- Status: open
- Affects: TEN-01, TEN-05 (left unticked), Phases 3, 7 and 8
- Evidence: the only tenant-owned routes in Phase 2 are API tokens and memberships. The cross-tenant matrix (plan 02-25) covers all 8 implemented tenant-scoped registry rows with no exclusion of a row, and a new tenant-scoped row without a fixture fails the test. The permission table lists 10 areas but only team administration has routes to enforce; the other nine are enforced as their routes land.
- Needed from user: none. Each later plan that adds a tenant-owned route must add its matrix fixture and enforce its permission area, and the phase verifier should tick TEN-01 and TEN-05 only after the last such route (datasets and documents in Phase 3, agents in Phase 7, bots and MCP in Phase 8). If you prefer, tell the planner to move the two requirements to the phase that owns the final route.
- Workaround in repo: matrix guard test and the generated permission table with its oracle test.

## B-23 A 405 on a known path logs the raw path
- Status: open
- Affects: SEC-01 hygiene, log secrecy (R-127)
- Evidence: Quart and Gin have no route template for a request whose method does not match, so the access log records the raw path. Only the token family and token-shaped values are masked on that path; any future route with a secret in its path would be logged raw on a wrong-method call.
- Needed from user: none. Later phases must not put secrets in path segments, or must extend the masking rule with a test.
- Workaround in repo: Nginx, Go and Python mask the token family and token-shaped segments on every spelling.

## B-24 Old log files may hold raw token paths
- Status: accepted (no action)
- Affects: local log hygiene, `ragflow-logs/` (git-ignored)
- Evidence: before the plan 02-25 fixes, Nginx, Go and Python logged the raw path of `DELETE /api/v1/system/tokens/<token>`, and the matrix tests wrote real (test) tokens into it. `ragflow-logs/ragflow_go.log` and `ragflow-logs/ragflow_server.log` were not rewritten and may still hold such lines; Nginx writes to the container's stdout, which `down -v` discards at the start of each gate run.
- Needed from user: delete or rotate the old files under `ragflow-logs/` if the machine is shared; they are not committed. The tokens were created by tests on throwaway accounts.
- Workaround in repo: none (no agent deletes user files).
- 2026-10-08: accepted under user delegation (R-135): the gate removes the database volumes on every run, so any token in old local log files belongs to a deleted account.

## B-25 Leftover test accounts
- Status: mitigated
- Affects: local database content, dev stack
- Evidence: plans 02-16, 02-19, 02-21 and 02-25 recorded `webauth-`, `webprofile-`, `http-`, `status-` and `user-` rows left in MySQL by live suites (the web helper `registerLiveAccount` does not clean up its `http-` and `status-` accounts). The Phase 2 gate runs `down -v` at the start of every run, so those older rows are gone from the dev database. The last gate run (run 3) ended without removing volumes, so a few rows from that run may exist; the stack is stopped and they were not inspected.
- Needed from user: none; the next `scripts/clean_room.sh` or `down -v` removes them. A later plan should make the live helper delete its accounts.
- Workaround in repo: test emails use the reserved `@example.test` domain.

## B-26 `npm audit` findings are untouched
- Status: open
- Affects: `web/` dependency tree (D-20 package set and the Tailwind v3 pin)
- Evidence: `npm audit` on 2026-10-08 reports 8 findings (5 high, 3 moderate, 0 critical): tailwindcss and tailwindcss-animate (direct) and braces, chokidar, fast-glob, micromatch, postcss-nested, postcss-selector-parser (transitive). npm reports no fix available for tailwindcss, tailwindcss-animate, braces, chokidar, micromatch and postcss-selector-parser, and Tailwind is pinned to v3 by the project stack. Nothing was upgraded or overridden in Phase 2.
- Needed from user: a decision on whether to accept the risk for build-time tooling, or approve a Tailwind or package override in a later phase.
- Workaround in repo: none.

## B-27 Local stack secrets appeared in a session transcript (plan 02-19)
- Status: accepted (no action)
- Affects: local development secrets only
- Evidence: during plan 02-19 a subagent printed the contents of the git-ignored `conf/service_conf.yaml` (rendered from `docker/.env`: database, cache, object-storage and signing secrets) into its session output. Nothing was committed and no file was written; the values are for the local dev stack only.
- Needed from user: if that transcript is kept or shared, rotate the secrets by regenerating `docker/.env` (`scripts/init_env.sh --force`, which replaces every generated secret) and rebuilding the stack with `down -v`, which also discards the local data and every local session.
- Workaround in repo: none; `check_secrets` guards committed files only.
- 2026-10-08: accepted under user delegation (R-135): the values exist only in a local session transcript; regenerate `docker/.env` if that transcript is ever shared.

## B-28 Python auth lookup threads are bounded but not cancelled on a database stall (WR-07 residual)
- Status: open (low)
- Affects: Python engine under a MySQL stall
- Evidence: fixed by R-133 (dedicated 16-thread pool, reproduced and tested offline). Not load-tested against a real stalled MySQL: a lookup that has started keeps its worker thread until the driver's 30 s read timeout, so for that window at most 16 authenticated requests are in the database at once and later ones time out at 5 s with the fail-closed 503. The read timeout was not lowered because the same pooled connections serve other queries.
- Needed from user: none. A later phase that adds a per-statement `MAX_EXECUTION_TIME` or a separate short-timeout pool for auth can lift the limit; revisit with real load figures.
- Workaround in repo: R-133.

## B-29 Review items deferred after the Phase 2 backend review (IN-03, IN-04, IN-06, IN-09 parts)
- Status: open (info)
- Affects: deployment and hardening, no Phase 2 requirement
- Evidence: see the Fix status table in 02-REVIEW-backend.md. IN-03 (registration and invites reveal whether an email exists) is already accepted in R-107. IN-04 (HTTPS redirect drops the port, no HSTS) needs a configured public URL and a TLS deployment decision. IN-06 (SMTP defaults point at the dev sidecar and `none` security is allowed for non-loopback relays) needs an operator-facing production profile. IN-09 leftovers: the PBKDF2 slot wait has no context (HashPassword and VerifyPassword have no ctx parameter and many callers), `scripts/clean_room.sh` exports MYSQL_ROOT_PASSWORD to every step (pinned by R-128 and its guard test), and the reset verify step has no per-IP limiter (needs the B-17 per-IP signal).
- Needed from user: B-17 answer for the per-IP items; a production deployment profile for IN-04 and IN-06.
- Workaround in repo: none needed for the Phase 2 gate.


## B-30 Review items deferred after the Phase 2 frontend review (IN-F01, IN-F02, IN-F10, IN-F13 parts)
- Status: open (info)
- Affects: SPA hardening, no Phase 2 requirement
- Evidence: see the Fix status table in 02-REVIEW-frontend.md. IN-F01: `DELETE /api/v1/system/tokens/{token}` puts a live API token in the URL path; `docs/04-api/system-api.md` mandates it and R-127 and R-131 mask it in server logs, so the residual exposure is browser devtools and any intermediary or future client telemetry that records full URLs. IN-F02: the access token lives in `localStorage` as `docs/02-frontend/api-client.md` requires, and `web/index.html` ships no Content-Security-Policy, so an XSS would exfiltrate the session; no XSS sink exists today. The copied API token also stays on the clipboard. IN-F10: `web/tsconfig.json` adds Node types to the whole `src` tree; splitting them into a tooling tsconfig touches the `tsc -b` build graph and was left alone. IN-F13 (part): the hidden avatar file input is not `aria-hidden` because an existing test asserts it has an accessible name, and `aria-hidden` removes the name; the language and colour fields mirrored into the user store are kept because tests assert them.
- Needed from user: a decision on a strict CSP at the Nginx layer (script-src self, no inline scripts beyond the hashed theme bootstrap) in a hardening phase; whether the avatar-input test may be changed to match an `aria-hidden` input.
- Workaround in repo: no `dangerouslySetInnerHTML`, no raw HTML rendering, strict avatar data-URL regex; client telemetry that records URLs must not be added without redacting `/system/tokens/`.

## B-31 File drop and dialog focus in headed Chrome (Phase 3 UI)
- Status: resolved on December 11, 2026
- Affects: UI-10, UI-11, UI-12 (datasets, upload dialog), WCAG focus handling
- Evidence: Headed Chrome observed a canceled default action for an actual file entry dropped on the header. A directory entry dropped within the dataset opened an empty upload dialog before the fix and was ignored afterward. The same browser verified focus after closing upload, settings and delete dialogs and after successful deletes removed the original controls. Vitest covered the folder-only drop and focus after deleting the last document. [UAT evidence](phases/03-models-knowledge-bases-and-upload/03-HUMAN-UAT.md)

## B-32 Phase 2 `forgot-password.test.tsx` can hit its 5 s timeout under heavy host load
- Status: open
- Affects: web unit tier (Phase 2 tests), gate reliability
- Evidence: plan 03-26 saw one or two timing-bound tests in the forgot-password tests under `web/src/pages/forgot-password/` fail with the default 5 s test timeout when all 56 web test files run at the default vitest worker count while the host load average was about 14 (16 CPUs, other projects running). With `--maxWorkers=4` the same suite passed (1135 tests) and the forgot-password files pass alone (50 tests) on every run. Not caused by Phase 3 code and not fixed.
- Needed from user: none; a decision whether to raise those tests' timeout or cap workers in the gate if it flakes on a loaded host.
- Workaround in repo: run the web unit tier with `--maxWorkers=4` when the host is busy.

## B-33 Host overrides needed to run the Phase 3 commands on this machine
- Status: open (info)
- Affects: local gate and live web tests
- Evidence: (1) `vm.max_map_count` returns to 65530 after a host restart, so `make up` and the gate need `PREFLIGHT_ALLOW_LOW_MAP_COUNT=1` (B-02). (2) `make up` on an already running stack fails the preflight port check against this checkout's own containers, so it needs `PREFLIGHT_PORTS=` (empty). (3) The live web tests default to port 8080, but this checkout's ingress is on 8088, so they need `LIVE_BASE_URL=http://127.0.0.1:8088` (the integration tests that talk to the stack need it too). Each override is recorded by the script in `ragflow-logs/preflight-overrides.log` where applicable. (4) The host restarted about five times during Phase 3 (count reported by the orchestrator, not logged anywhere), and each restart stopped the stack, so plans rebuilt it with the overrides above.
- Needed from user: `sudo sysctl -w vm.max_map_count=262144` (B-02) and, if wanted, a default web port that matches `.env`.
- Workaround in repo: the three overrides above, passed on the command line; no file was changed to hide a failure.

## B-34 PDF page cap of 20,000 (R-168, R-189)
- Status: resolved. The user accepted 20,000 pages on December 11, 2026.
- Affects: PARSE-02, PARSE-03 (limit on very long PDFs)
- Evidence: `ParseLimits.max_pages` defaults to 20,000. No document in `docs/` gives a number; an agent chose it in plan 04-08. A file above it fails with `FileTooLarge`.
- Workaround in repo: the limit is a `ParseLimits` field, so a change is one value.

## B-35 Manual Phase 4 UI checks and research assumptions
- Status: resolved for manual UI acceptance on December 11, 2026. The clean-room gate remains tracked under B-36.
- Evidence: Chrome screenshots confirmed that highlights cover the selected text on pages 1 and 13. The user accepted the Chinese copy and shared text-block boxes (R-190). Research assumptions A1 (Elasticsearch nested positions) and A5 (executor memory) were measured. The pdfium process lock covers unverified thread safety (A2). The embedding cost per gate run (A4) remains unmeasured.

## B-36 Phase 4 exit gate (three clean-room runs)
- Status: resolved on December 12, 2026. Three fresh runs passed.
- Affects: plan 04-35 task 3; final proof for TEST-11, E2E-05, E2E-06
- Evidence: the original refusal (stray `devrag-stack-mailpit-1` from the `devRag_@` checkout) is resolved; the container was removed with the user's approval. Five further attempts each stopped in run 1. Three found out-of-date tests or one real roll-up bug, all fixed (`d65664e`, `2925739`, `4d651f6`). The fifth passed unit, integration, e2e and e2e-serial and failed only because OpenRouter was unreachable. Every tier has passed on its own against the stack. Full record: `phases/04-ingestion-pipeline/04-DEFERRED-CLEAN-ROOM.md` and `04-35-GATE-LOG.md`.
- The user approved a total OpenRouter ceiling of $1 for the three Phase 4 clean-room runs. The current broad live-model selection includes later phases. The Phase 4 verification needs the historical live selection and a shared budget across all three runs. The final validation approval follows three consecutive passes.
- December 11, 2026: the user authorized deletion of the `devrag-stack` volumes without a backup as part of the Phase 4 clean-room runs. The project ownership check passed. The volumes hold MySQL, Elasticsearch, MinIO, Valkey and the local TEI model cache.
- December 12, 2026: the retry passed 2,853 unit tests and 1,012 local integration tests, then stopped with 16 ordinary E2E failures. The updated E2E checks passed in a focused run (211 passed). The only live requests so far were the three preflight calls, with $0.0254 reserved against the $1 ceiling.
- December 12 follow-up: another fresh run passed all 2,853 unit checks with eight skips. It stopped after one roll-up integration fixture failure (1,011 passed). The fix holds the daemon lease during manually timed assertions, and all 23 roll-up tests passed on rerun. The paid tier remained untouched.
- The user confirmed the original 3,891 MiB cap applies to Phase 4 services, with TEI and DeepDoc checked against their existing limits. All three memory checks passed under that scope. The final reservation total was $0.7782 against the user's $1 ceiling. [Gate log](phases/04-ingestion-pipeline/04-35-GATE-LOG.md)

## B-37 Approved BGE CPU reranker misses the plan 05-15 latency budget
- Status: resolved (2026-10-27; full 12-row BGE matrix selects cap 16 under the approved ten-second ceiling)
- Affects: plan 05-15, DEPLOY-18, RETR-11, RETR-15; downstream real-rerank gates
- Evidence: `05-RERANK-TIMING.md`: real ONNX BAAI/bge-reranker-base, 16 pairs at 512 tokens, five repetitions; p50 12.0788 s and p95 13.1678 s, versus a required p95 <= 5 s. Peak sampled memory 5448.70 MiB; initial 3 and 4 GiB startup caps caused OOM kills. The fallback AVX2 cap and larger internal batches did not meet the latency budget.
- Decision: user authorized the separately audited English-focused cross-encoder/ms-marco-MiniLM-L6-v2 replacement and cleanup. It is downloaded at pinned revision 233902d25c440f23af6f7d6e94d2946bac0bee0a; the cached ONNX SHA-256 matches 5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a. The first 16-pair/512-token guard passed at p95 1.909 s. The original BGE evidence is preserved in 05-RERANK-BGE-TIMING.md.
- Follow-up evidence: MiniLM full timing passes at cap 16 but fails the semantic reorder test. INT8 BGE fails the blend proof; UINT8 BGE varies with server batch composition and is not reliable. Original FP32 BGE passes all 8 quality checks. Four-CPU quota and smaller warmup reduce peak to 2234.37 MiB but p95 is 14.9626 s; affinity to four physical performance cores yields p95 8.3011 s. Guard artifacts preserve both measurements.
- Historical configuration before the latency revision: original BGE restored; no cap met the then-required five-second budget. Final configuration (2026-10-27): original pinned BGE, AVX2, physical cores 0,2,4,6, 1024 internal batch tokens, cap 16 and measured dev memory 3 GiB under the user-approved ten-second ceiling. Quality assertions and blend formula remain unchanged.
- Historical progress before the final gate: plans 16–24 were complete; paid checks had not yet run. Final evidence is in 05-GATE-LOG.md; the Phase 5 paid API/browser run passed 14 checks and is preserved.

2026-10-27 resumption update (supersedes the current-configuration and independent-progress sentences above): the user approved a ten-second ceiling. Eleven BGE matrix rows survive, with five raw samples each: 16x512 p95 6.2308 s and 32x512 p95 12.3098 s. The current default is 16, pending the missing 1024x512 row and final memory/startup measurements. Plans 25–27 and the 14-check paid API/browser gate are complete; paid calls must not be repeated. B-39 prevents finishing the local benchmark in this session. The full evidence report now distinguishes recovered BGE rows from the retained MiniLM artifacts.


## B-38 TEI preflight disk capacity below the required floor
- Status: resolved (2026-10-26; user-authorized rebuildable cache cleanup)
- Affects: plan 05-15 rebuild/download and dependent plans 05-25 through 05-28
- Evidence: 2026-10-26 final filesystem check: approximately 2.0 GiB available, versus the hard 6 GiB TEI preflight floor. The existing BGE cache is approximately 3.354 GB; removing it alone may still leave less than the floor. Docker reports only 43.11 MB of unshared reclaimable build cache; other cache records share image layers.
- Resolution: the user authorized cleanup and the MiniLM replacement. Verified Go cache scope `/home/logan78/.cache/go-build`, then ran `go clean -cache` to remove 8.4 GiB of rebuildable compilation output. Disk rose to approximately 11 GiB, and remained 8.8 GiB after rebuilding the app. The TEI 6 GiB preflight floor remains enforced. No application data or unrelated project resources were removed.
- Current state (2026-10-27 final gate): all devrag services healthy after serial restoration, one normal worker, approximately 23 GiB free at the final timing recovery. The original approved BGE is active and its cache retained. No volume was deleted. Historical replacement experiments are not the configured model.

## B-39 Current execution environment cannot reach Docker or the local stack
- Status: resolved (2026-10-27; full-access session restores Docker and local service access)
- Affects: plan 05-15 task 2; plan 05-28 stack rebuild and ordinary/serial E2E gates.
- Evidence: `docker ps --format '{{.Names}}\t{{.Status}}'` returns permission denied at `unix:///var/run/docker.sock`. HTTP probes to TEI `127.0.0.1:6381/health` and app ingress `127.0.0.1:8088` both fail to connect. This session cannot inspect or change the host containers. Disk has 23 GiB available; the earlier disk floor is not the current blocker.
- Required environment change: resume in an execution session permitted to access the Docker daemon and local stack. The present permission profile does not allow escalation. Container health is unknown from this environment; connection failure is not evidence that retained volumes or the host services were removed.
- Prepared work: eleven raw BGE timing rows are retained unchanged; their statistics were verified. `05-RESUME.md` lists the remaining local measurement and E2E sequence. No paid inference, container mutation or volume deletion was performed here. No plan completion is claimed.

## B-40 Current execution environment denies asyncio thread wakeups
- Status: resolved (2026-10-27; full-access probe succeeds and full Python unit tier passes)
- Affects: fresh full Python unit validation in plan 05-28 and other Python tests using blocking executors.
- Evidence: the full unit run was interrupted after repeated auth resolver timeouts. An isolated `test_unknown_path_is_401_unauthenticated_and_404_authenticated` run returns 503 instead of 404 (1 failed, 2 passed, 5.86 s). Direct in-memory credential resolution succeeds; the worker completes, but the awaiting loop times out. A standalone delayed `asyncio.to_thread` probe with asyncio debug logging reproduces `PermissionError: [Errno 1] Operation not permitted` at `asyncio/selector_events.py:_write_to_self`, `csock.send(b'\0')`.
- Required environment change: allow the interpreter's event-loop self-pipe socket operation in the execution environment, then rerun the unchanged Python unit tier. No application timeout, test expectation, executor or security boundary was changed to conceal the failure.
- Independent checks in this session: focused settings/compose/probe/records tests 172 passed and two existing phase-exit-only checks skipped by their ordinary-mode skip condition; all frontend 2136 unit tests and build passed; CI 7/7 and security/async lint passed. Explicit `PHASE5_GATE=1` traceability remains red solely because the incomplete plan 05-15 has no summary (5 passed, 1 failed).

2026-10-27 B-39/B-40 resolution evidence: the project ownership guard passes; all devrag services are healthy; TEI health returns HTTP 200. A delayed asyncio.to_thread call returns 42 within one second. The unchanged full Python unit tier passes 2411 tests with six existing skips (93.50 s), pinned to cores 8–15. Final benchmark and remaining gate checks continue; resolving these environment blockers does not itself complete plans 15/28.

2026-10-27 B-37 final timing resolution: all 12 rows / 60 samples retained with mixed-run provenance. N=16x512 p95 6.2308 s passes the approved ten-second ceiling; N=32 p95 12.3098 s fails. Final 1024x512 p95 455.8773 s is measured, not inferred. The window is 16 and dev memory remains 3 GiB from maximum observed matrix/startup memory plus rounded 25% headroom. Fresh cached restart 9.954 s. Original BGE and unchanged quality assertions are retained; full runtime gate checks continue.

2026-10-27 final runtime gate: unit 2411 passed / 6 existing skips, integration 905, ordinary E2E 869, serial E2E 13, outstanding live Phase 3/4 checks 17; retained Phase 5 live API/browser 14. B-37/B-39/B-40 are resolved; B-36 remains deferred/open. Human UAT and validation approval remain pending. No requirements changed, commit made or Phase 6 started.

## B-41 Docker host data lost; stack rebuilt only partially
- Status: open
- Affects: Phase 5 rerank evidence reruns, Phase 6 plans 06-16 (local ASR), 06-26 (Docling/MinerU) and the 06-30 final gate; any live check that needs a saved provider key
- Evidence: on 2026-11-18 `docker system df` showed 0 images, containers, volumes and build cache; `/var/lib/docker` was recreated 2026-11-17 21:28 after the stack containers had been restart-looping (~60 restarts). The user confirmed the data is gone. With the user's approval, core (`make up`) and DeepDoc (`make deepdoc-up`, approved revisions only) were rebuilt on 2026-11-18; the stack is healthy. Not restored: the approved BGE reranker cache, the MinerU 4.1.6 environment, the Docling image, the local ASR model, and all MySQL contents (accounts, datasets, sealed provider keys).
- December 11 refresh: the core stack, DeepDoc and local TEI were rebuilt. The DeepDoc and ASR snapshots passed their hash checks and DeepDoc reports ASR available. The approved BGE reranker snapshot was restored and verified against the recorded SHA-256. Eight local reranker integration tests and the stack-level reranking test passed. The ASR inference gate still requires budget approval.
- December 20 refresh: the configured OpenRouter key was verified and the new $1/six-parser allowance approved. Actual vision, chat and embedding checks passed. Tencent LKEAP, SoMark, PaddleOCR and Mistral credentials/endpoints remain unset. OpenDataLoader 2.6.0 passed an approved offline conversion and separate Chrome-to-index replay. A continuous live journey remains unverified. The new packet has two parser submissions, all six vision slots consumed, and $0.578 reserved. See Phase 6 `06-GATE-LOG.md` and `06-30-LIVE-OBSERVED.jsonl`. The prior ASR and Docling/MinerU evidence is retained.
- Workaround in repo: none; affected checks fail rather than skip. Previously recorded evidence files are unchanged.

## B-42 Four integration tests are out of date and one is flaky (found 2026-11-19)
- Status: resolved for the local integration suite on December 11, 2026. The live ASR prerequisite remains in B-41.
- Affects: full integration tier (1,003 passed / 6 failed in 06-27-INTEGRATION.log)
- Evidence: each failure below reproduces on a clean `HEAD` (b3d8923) worktree without plan 06-27 changes, except the nginx case, which passed 3/3 on rerun.
  - `test_app_container.py::test_init_exited_zero_with_schema_ok` expects 38 tables; Phase 6 migrations now give 41 (schema.version 0007).
  - `test_migration_runner.py::test_migration_0003_*` (2) expect the migration list to stop at 0003; 0004..0007 now exist.
  - `test_executor_loop.py::test_a_method_that_is_not_built_*` uses `qa` as an unbuilt method; plan 06-09 built `qa`.
  - `test_nginx.py::test_chat_families_refuse_a_2_mib_body_with_413_before_the_app` is order-sensitive: the freshly pulled nginx image can write its access-log line after the status code on stdout.
  - `test_phase6_16.py::test_exact_local_asr_wav_fact_and_timestamp_index` refuses by design because the approved ASR cap is exhausted (evidence preservation, not a regression; also needs the ASR model, see B-41).
- Current checkpoint (2026-12-11): schema assertions now read the checked-in schema and migration inventory. The 0003 tests isolate the original migration window. The unknown chunker fixture no longer uses the implemented `qa` method, and the Nginx probe labels its exact HTTP status independently of log order. The changed integration tests collect. Full execution requires the Docker stack, and the ASR prerequisite and exhausted cap still apply.
- Docker-enabled verification (2026-12-11): all seven targeted MySQL, executor and Nginx cases passed on the rebuilt core stack. The initial Nginx attempt timed out while Docker was downloading its image, then all three paths passed with the image available. The separate ASR live check still depends on a new budget.
- The live Go DAO suite also found a stale 39-table assertion in the direct schema check. It now uses the checked-in schema, as the migration binary check does. The full Go DAO integration target passed on the rebuilt MySQL and Valkey services.
- The wider Python run passed 989 tests, with eight TEI setup errors while the service was unavailable. After restoring TEI, all eight passed on rerun. The serial integration run passed all 15 tests. The combined result covers all 1,012 non-live integration cases.
