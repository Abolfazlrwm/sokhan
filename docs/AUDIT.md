# Sokhan — engineering audit

Living register of the end-to-end audit started on 2026-12-05 against
`main @ 12a8d39` (v1.5.0). Every finding has a severity, the files it
touches, a status and — once closed — the PR that closed it. Nothing here
is an estimate: each "observed" line comes from a command that was run.

Severity scale:

- **Critical** — data loss, broken upgrades/installs, or a remotely
  exploitable weakness.
- **High** — wrong results, abuse of paid resources, or a hard failure on a
  supported platform.
- **Medium** — defence-in-depth gaps, robustness, misleading docs.
- **Low** — hygiene, polish, minor inconsistencies.

Status: **Open**, **Fixed** (with the commit on `audit/engineering-fixes`, PR #55), **Won't fix** (with the reason).

## Phase 0 — baseline (observed)

Environment: Windows 11, CPython 3.11.16 (uv venv), Node 24.16 / npm 12,
Docker 29.6. Clean clone of `origin/main`. The maintainer's local folder
was verified byte-identical to `origin/main` (line endings aside) before
any work started, so no unpushed work was at risk.

| Check | Command | Result |
|---|---|---|
| Lint | `ruff check backend bot training benchmarks space deploy scripts` | ✅ clean (ruff 0.17.6) |
| Format | `ruff format --check …` (same dirs) | ❌ 40 files would be reformatted — formatting is not enforced anywhere |
| Types | `mypy --config-file backend/pyproject.toml backend/sokhan` | ✅ 41 files, no issues (mypy 2.4.1); bot is not type-checked |
| Tests | `pytest -m "not gpu_optional" backend/tests bot/tests --cov-branch` | ✅ 248 passed, 1 deselected, 168 s |
| Coverage | same run, branch coverage | **84 %** total (2464 statements, 590 branches); bot: `handlers.py` 33 %, `client.py` 28 %, `main.py` 0 % |
| Web build | `cd web && npm ci && npm run build` | ✅ 11 static pages + 1 dynamic route |
| Web lint | `npm run lint` | ❌ no `lint` script and no ESLint config exist |
| Compose | `docker compose -f deploy/docker-compose.yml config -q` | ✅ (with `POSTGRES_PASSWORD` set) |
| Secrets (history) | `gitleaks git` over 183 commits | ✅ no leaks |
| Secrets (tree) | `gitleaks dir` over the tracked files (`git archive HEAD`) | ✅ no leaks |
| Python deps | `pip-audit` (backend + bot env) | ✅ no known vulnerabilities |
| JS deps | `npm audit` | ✅ 0 vulnerabilities |
| GitHub Actions | last 40 runs on `main` | ✅ all green (some superseded runs cancelled by concurrency) |

Repository facts:

- The GitHub description advertises **"Telegram + MCP"**, but no MCP server
  exists anywhere in the tree (`git grep -i mcp` finds nothing) — see MCP-01.
- `main` has branch protection without required status checks or reviews.

## Findings

### Security

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| SEC-01 | High | Uploads are read fully into memory (`file.file.read()`) before the size check — a 200 MB cap means 200 MB of RAM per concurrent upload on both upload routes | `api/routes_jobs.py`, `api/routes_openai.py` | Fixed (06c255a) |
| SEC-02 | High | Quota bypass: the monthly gate only checks `used >= limit`, and usage is recorded at completion, so a free user can queue any number of jobs (each up to the per-file cap) while `used` is still 0 | `api/limits.py`, `core/quota.py` | Fixed (06c255a) |
| SEC-03 | High | Per-file cap bypass: the cap is checked against container **metadata** (`probe_duration_seconds`), which the uploader controls; a long file with a forged short duration is transcribed in full | `api/routes_jobs.py`, `worker/pipeline.py` | Fixed (06c255a) |
| SEC-04 | Medium | OpenAI-compatible route leaks the temp upload when transcription raises, and passes an unvalidated `language` to the engine (500 + leaked file) | `api/routes_openai.py` | Fixed (06c255a) |
| SEC-05 | Medium | Web dashboard sends no security headers (CSP, `X-Frame-Options`/`frame-ancestors`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`) | `web/next.config.mjs` | Fixed (134ba13) |
| SEC-06 | Medium | No `.dockerignore`: `web/Dockerfile` does `COPY . .`, so a local `node_modules/`, `.next/` or `.env.local` is shipped into the build context and possibly the image | `backend/`, `web/` | Fixed (c90bf2e) |
| SEC-07 | Medium | Images are not pinned by digest, have no `HEALTHCHECK`; compose services have no health checks for api/web | `backend/Dockerfile`, `web/Dockerfile`, `deploy/docker-compose.yml` | Fixed (c90bf2e, c23988b) — health checks, base images pinned by digest (verified against Docker Hub by CI), Dependabot refreshes them |
| SEC-08 | Medium | Login throttle keys on `(client IP, email)`, but in the compose topology every browser request reaches the API from the `web` container's IP, so the key collapses to the email: anyone can lock a user out of web sign-in for 15 min with 10 bad passwords. Next.js keeps a client-supplied `X-Forwarded-For` as-is, so trusting it would make things worse | `api/routes_auth.py`, `core/throttle.py` | Fixed (a431a0d) |
| SEC-09 | Low | Failed job errors store and return raw exception text (may include server paths such as `/data/audio/<id>.mp3`) | `worker/pipeline.py` | Fixed (06c255a) |
| SEC-10 | Low | Login answers faster for unknown emails (no dummy scrypt) — a timing oracle; registration already discloses existing emails via 409, so impact is low | `api/routes_auth.py` | Fixed (a431a0d) |
| SEC-11 | Low | Webhooks carry no delivery id, so receivers can only dedupe on `(job_id, event)`; the timestamp window (5 min) is the only replay control | `core/webhooks.py` | Fixed (d2f65a1) |
| SEC-12 | Low | `benchmark.yml` uses `actions/upload-artifact@v7.0.2` by tag, not by commit SHA (every other action is SHA-pinned) | `.github/workflows/benchmark.yml` | Fixed (d2f65a1) |

Verified **not** vulnerable (no change needed): constant-time comparison for
`ADMIN_API_KEY`, `BOT_API_SECRET`, CSRF and webhook HMAC
(`secrets.compare_digest` / `hmac.compare_digest`); webhook SSRF guard pins
the resolved address, refuses redirects and proxies; search escapes
`%`/`_`/`\` and uses bound parameters (no SQL injection); upload filenames
never reach the filesystem (stored as `<uuid><allow-listed suffix>`); the
dashboard renders transcripts as React text (no `dangerouslySetInnerHTML`
except the constant theme script); session cookie is `HttpOnly`,
`SameSite=Lax`, `Secure` on HTTPS; Postgres and Redis are not published by
compose.

### Correctness (backend)

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| COR-01 | Critical | Schema management is broken for upgrades: the API runs `Base.metadata.create_all()` at startup and never stamps `alembic_version`, so the documented `alembic upgrade head` fails on every compose install (it replays `0001` and hits "relation users already exists"), and databases created by older releases never receive new columns (`create_all` does not alter tables) | `main.py`, `db.py`, `alembic/` | Fixed (1653fdf) |
| COR-02 | High | Python 3.10 is advertised (`requires-python >=3.10`, classifiers) but `datetime.UTC` (3.11+) is imported in `models.py` and `core/plans.py`: the package installs on 3.10 and fails at import | `backend/pyproject.toml`, `models.py`, `core/plans.py` | Fixed (42a95d8) |
| COR-03 | Medium | The OpenAI-compatible route skips `FA_POLISH`, so the same audio gets different text from `/v1/audio/transcriptions` and `/jobs` although `.env.example` documents the polish as "applied to every finished transcript" | `api/routes_openai.py`, `worker/pipeline.py` | Fixed (06c255a) |
| COR-04 | Medium | A worker killed mid-job (OOM, redeploy) leaves the job in `processing` forever: the task is acked early and `process_job` refuses to touch `processing` rows | `worker/pipeline.py`, `worker/tasks.py` | Fixed (c22a754) |
| COR-05 | Medium | `/healthz` is a static liveness answer; there is no readiness probe that checks the database (and broker when Celery is on) | `api/routes_misc.py` | Fixed (c90bf2e) |
| COR-06 | Low | `GET /jobs?limit=-1` is passed to SQL as `LIMIT -1` (unbounded on SQLite, 500 on Postgres) | `api/routes_jobs.py` | Fixed (06c255a) |
| COR-07 | Low | `max_retries=1` on the Celery task has no effect (no `autoretry_for`/`self.retry`) | `worker/tasks.py` | Fixed (c22a754) |
| COR-08 | Low | Five bot client tests were emptied by accident in `b3b43e3` (file kept, content lost) | `bot/tests/test_client_errors.py` | Fixed (0ac7d4a) |

### ASR quality and Persian text

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| ASR-01 | Medium | Search normalization ignores Arabic diacritics (harakat), Persian/Arabic-Indic vs Latin digits, and presentation-form code points (NFKC), so "کتاب" does not find "کِتاب" and "۱۲" does not find "12" | `core/persian.py`, `search.py` | Fixed (0516a7c) |
| ASR-02 | Medium | The fixture is 12 clips (~1 minute of audio); WER deltas of a few points are within noise at that size. The docs present point deltas without an uncertainty statement | `benchmarks/README.md`, `README*.md` | Fixed (40feb0d) — bootstrap CIs and paired comparisons; docs state which differences are significant |
| ASR-03 | Low | Benchmark result files do not record the fixture hash or package versions, so a later run cannot prove it measured the same inputs with the same stack | `benchmarks/benchmark_wer.py` | Fixed (40feb0d) — fixture hash, package versions, commit recorded per run |

### Training pipeline

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| TRN-01 | Medium | `prepare_common_voice.py` reads `validated.tsv`, which also contains Common Voice's `test`/`dev` clips and speakers — a model trained from that manifest can be evaluated on clips (and voices) it saw | `training/prepare_common_voice.py` | Fixed (402c710) |
| TRN-02 | Medium | The in-loop eval split is the unshuffled tail of the manifest, not speaker-disjoint, and no seed is set — eval WER is optimistic and runs are not reproducible | `training/train_whisper_lora.py` | Fixed (402c710) |
| TRN-03 | Low | No duplicate-sentence filtering; training requirements are lower-bound only | `training/` | Fixed (402c710) |
| TRN-04 | Low | `training/smoke_test.py` (CPU, no GPU) is not run in CI | `.github/workflows/ci.yml` | Fixed (402c710, 128b212) — CI smoke test incl. the CTranslate2 export |

### Web dashboard

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| WEB-01 | Medium | No ESLint config / `lint` script; type errors are only caught by `next build` | `web/package.json` | Fixed (134ba13) |
| WEB-02 | Low | No automated check that `messages/fa.json` and `messages/en.json` carry the same keys | `web/messages/` | Fixed (134ba13) |
| WEB-03 | Low | No component/E2E tests for the main flow (login → upload → progress → transcript) | `web/` | Fixed (ae6154a) — Playwright journey in CI |

### Telegram bot

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| BOT-01 | High | The bot's handlers are `async` but call a **synchronous** `httpx.Client` (30 s timeout, multi-MB uploads): every backend call blocks the event loop, freezing the bot for all chats | `bot/sokhan_bot/handlers.py`, `client.py` | Fixed (0ac7d4a) |
| BOT-02 | Medium | Files above Telegram's 20 MB Bot-API download limit fail with a generic "download failed" instead of an explanation; non-audio documents are uploaded and rejected with an English status code inside a Persian message | `bot/sokhan_bot/handlers.py` | Fixed (0ac7d4a) |
| BOT-03 | Low | `/track` and the summary callback put an unvalidated job id into the API path | `bot/sokhan_bot/handlers.py` | Fixed (0ac7d4a) |
| BOT-04 | Low | Bot code is not type-checked in CI | `.github/workflows/ci.yml` | Fixed (0ac7d4a, bc76b7e) |

### DevOps, CI/CD and supply chain

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| OPS-01 | Medium | CI tests one Python version (3.12) although 3.10–3.12 are advertised (and 3.10 is broken, COR-02) | `ci.yml` | Fixed (bc76b7e) |
| OPS-02 | Medium | No CI job runs the test-suite against a real Postgres (search uses `pg_trgm` only there; migrations are never exercised) | `ci.yml` | Fixed (bc76b7e) |
| OPS-03 | Medium | The compose smoke stops at `/healthz`; it never runs a transcription end-to-end, so worker/queue wiring is untested | `ci.yml` | Fixed (c90bf2e, bc76b7e) |
| OPS-04 | Low | `hashFiles(...)` guards left over from the scaffolding phase make every CI step conditional although all paths exist | `ci.yml` | Fixed (bc76b7e) |
| OPS-05 | Low | No image vulnerability scan (Trivy) of the published images | `docker.yml` | Fixed (c23988b) — Trivy on published images, SARIF to code scanning |
| OPS-06 | Low | `pre-commit` lacks `ruff format` and a secret scanner; formatting is not enforced (40 files drift) | `.pre-commit-config.yaml` | Fixed (ee67b93, bc76b7e) |
| OPS-07 | Low | `pr-title.yml` rejects `style`/`security` types that CONTRIBUTING-style guides commonly use; no coverage floor is enforced | `pr-title.yml`, `ci.yml` | Fixed (bc76b7e) |

### MCP

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| MCP-01 | Medium | The repository description promises MCP but there is no MCP server | — | Fixed (MCP server, see below) |

### Documentation and developer experience

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| DOC-01 | Medium | README upgrade instructions (`alembic upgrade head`) cannot work on installs created by the API (COR-01) | `README.md`, `README.fa.md` | Fixed (1653fdf) |
| DOC-02 | Low | No Makefile/justfile for the common commands; no deploy/troubleshooting/FAQ pages | repo root, `docs/` | Fixed (0a205f5) |

### Found during the fix phase

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| SRCH-01 | High | Postgres search OR-ed `similarity(text_normalized, q) > 0`, true for any transcript sharing one trigram with the query: practically every Persian transcript matched every search on Postgres | `search.py` | Fixed (0516a7c) — `%>` word-similarity operator, CI postgres test |
| MIG-01 | Low | `users.telegram_id` was a unique *constraint* in the model but a unique *index* in migration 0001 (found by the new autogenerate parity test) | `models.py` | Fixed (1653fdf) |
| TYP-01 | Low | numpy array annotations type-checked only against the newest numpy stubs; Python 3.10 (older numpy) failed mypy | `core/audio.py`, `core/chunking.py`, `diarization/energy.py` | Fixed |

## Phase 1 — results (observed)

| Check | Result |
|---|---|
| Tests (backend + bot + MCP, SQLite) | 349 passed, 1 skipped (Postgres-only test), 1 deselected (`gpu_optional`) |
| Tests on Postgres 16 (CI `postgres` job) | passed |
| Tests on CPython 3.10 | passed locally (3.10.19) and in the CI matrix |
| Coverage (branch) | 84 % total; bot `handlers.py` 33 % → 56 %; floor 82 % enforced in CI |
| Lint / format / types | ruff check + ruff format clean; mypy clean for backend, bot and MCP server |
| Web | ESLint 0 warnings, `tsc --noEmit`, catalogue parity, `next build` OK; `npm audit` 0 vulnerabilities |
| Compose smoke (CI) | API reaches `/readyz` = ready on Postgres + Redis (migrations run at startup) |

Open items are kept above with their original severity; none is Critical or
High.

## Phase 2 — results (v1.7, observed)

Every finding of the register is closed. Found and fixed during phase 2:

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| ASR-04 | Medium | Published WER aligned the *concatenated* transcripts, letting the aligner match words across clip boundaries: every headline number was 1.2–2.5 points too optimistic (turbo 37.5% → 40.0%) | `benchmarks/benchmark_wer.py` | Fixed (40feb0d) — per-utterance corpus WER, docs corrected |
| ASR-05 | Medium | Docs claimed turbo beats medium and the fine-tune beats small; on 12 clips both differences are inside the 95 % interval (−24.7..+3.5 and −20.5..+11.3) | `README*.md`, model cards | Fixed (40feb0d) — claims restated with their uncertainty |
| CLI-01 | Low | `sokhan stats` called `dict()` on a SQLAlchemy result (TypeError) — caught by its test before release; same pattern in the metrics collector failed mypy on 3.10 | `cli.py`, `observability.py` | Fixed (e3c05b3, 118c7f7) |
| TST-01 | Low | Postgres CI job: a test's `DROP SCHEMA` deadlocked with an inline job thread left running by the previous test (test isolation only) | `backend/tests/conftest.py` | Fixed (118c7f7) |
| TRN-05 | Low | `smoke_test.py` crashed instead of skipping when the CTranslate2 converter was missing | `training/smoke_test.py` | Fixed (128b212) |

| Check | Result |
|---|---|
| Python suite (backend + bot + MCP + training, SQLite) | 382 passed, 1 skipped (Postgres-only), 1 deselected (`gpu_optional`) |
| Postgres 16 job, Python 3.10/3.11/3.12 matrix | green in CI |
| Playwright E2E (real dashboard + API, Chromium in CI, Edge locally) | 2 passed |
| Training smoke (whisper-tiny on CPU, transformers 5.26, torch 2.15) | train loop, speaker-disjoint eval, adapter merge passed in CI |
| Web | ESLint 0 warnings, tsc, catalogue parity (180 keys), `next build`; `npm audit` 0 vulnerabilities |
| Supply chain | base images pinned by digest and pulled from Docker Hub by CI; Trivy SARIF on publish |

## Phase 3 — full-stack review (1.9.1, observed)

Review of `main @ 1fb8628` (v1.9.0) on branch `fix/deep-review-hardening`
(PR #63). Each finding was reproduced before it was fixed — by a failing
test, a script against the running API, or the production dashboard build —
and each fix ships with a regression test.

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| WEB-04 | High | Dashboard uploads over 10 MB hung: Next.js forwards rewritten `/api` bodies through a copy capped at `middlewareClientMaxBodySize` (10 MB default) and sent a truncated body; reproduced with a 23 MB upload through `next start` and with a 13 MB E2E upload | `web/next.config.mjs`, `web/Dockerfile`, `deploy/docker-compose.yml` | Fixed (5be2b8b) — limit = `MAX_UPLOAD_MB` + 1 MB, E2E test |
| COR-09 | High | With the broker unreachable, `POST /jobs` answered 500 after committing a queued row that held the user's monthly allowance until a worker restart | `api/routes_jobs.py` | Fixed (cc1d389) — compare-and-delete, 503 + `Retry-After` |
| SEC-13 | Medium | `secrets.compare_digest` raised on non-ASCII header/cookie values: CSRF token, admin key, bot secret, metrics token and device cookie gave pre-auth 500s | `auth.py`, `api/deps.py`, `api/routes_auth.py`, `observability.py`, `core/webhooks.py` | Fixed (3e096da) |
| SEC-14 | Medium | Unpaired surrogates in JSON (`"\ud800"`) crashed register/login/token-login/account deletion with 500s; FastAPI's 422 echoed submitted values, passwords included | `schemas.py`, `main.py` | Fixed (86720de) |
| SEC-15 | Medium | Anyone could register `tg-<id>@telegram.sokhan.local`, making that Telegram user's first bot login collide on the unique email forever | `api/routes_auth.py` | Fixed (8be0cf5) |
| BOT-05 | Medium | The bot's token store was created with the process umask (0644: tokens readable by local users), renamed without fsync, and an unreadable file crash-looped the bot | `bot/sokhan_bot/store.py` | Fixed (c031f6a) — crash loop reproduced by tests; the mode follows from `open()` under the default umask and is guarded by a POSIX-only test |
| COR-10 | Medium | Concurrent sign-ups (web) or first bot logins (Telegram) raced past the duplicate check into an unhandled `IntegrityError` (500) | `api/routes_auth.py` | Fixed (8be0cf5) — 409 / resume |
| COR-11 | Medium | Upload names were stored verbatim: path components and bidi overrides displayed, ESC broke the DOCX export (500), quotes broke `Content-Disposition`, > 255 characters failed the PostgreSQL INSERT after the audio was stored | `core/filenames.py`, `api/routes_jobs.py` | Fixed (c2aa944) — reproduced on SQLite except the length limit, which only PostgreSQL enforces (`VARCHAR(255)`); the CI Postgres job runs the 310-character upload test |
| COR-12 | Medium | A summarizer exception failed a fully transcribed job; `httpx.InvalidURL` (malformed `LLM_API_BASE`) escaped the summarizer's handler | `worker/pipeline.py`, `core/summary.py` | Fixed (3cd453d) |
| EXP-01 | Medium | DOCX: XML-invalid characters raised a 500; Persian documents were left-to-right | `core/formats.py` | Fixed (f4e4cc8) |
| EXP-02 | Medium | A blank line in recognized text split an SRT/WebVTT cue (found by Hypothesis) | `core/formats.py` | Fixed (720f513) |
| PERF-01 | Medium | Job list and search loaded every listed transcript; median `GET /jobs` over 100 one-hour transcripts 202.0 ms → 34.0 ms | `models.py`, `search.py`, `api/routes_jobs.py` | Fixed (a8ec3f1) — `benchmarks/api_list_latency.py` |
| PERF-03 | Medium | Upload pre-checks held the account row lock (PostgreSQL) and a pooled connection while files were copied, probed or decoded | `api/limits.py`, `api/routes_jobs.py`, `api/routes_openai.py` | Fixed (2066476) |
| PERF-02 | Low | Account export lazy-loaded segments per job: 3 + N queries | `api/routes_account.py` | Fixed (eb04220) |
| COR-13 | Low | `merge_chunks` sorted before clamping, so a segment clamped to 0 s could precede an earlier-ending one (found by Hypothesis) | `core/merge.py` | Fixed (720f513) |
| WEB-05 | Low | Upload errors 413, 422 and 503 all showed "something went wrong" | `web/src/app/[locale]/new/page.tsx`, `web/messages/*.json` | Fixed (893b901) — E2E test |
| OPS-08 | Low | Dependabot PR #53's lockfile was written by npm 11 and rejected by `npm ci` on npm 10; release versions were bumped by hand with no check; the benchmark workflow comment stated a 1-point gate while running with 2 | `web/package-lock.json`, `scripts/check_versions.py`, workflows | Fixed (d46284c, b774471, baea619) |
| OPS-09 | Low | Starlette 1.x deprecation warnings from `HTTP_422_UNPROCESSABLE_ENTITY` | `api/*.py` | Fixed (aa6c5a7) |

Open by design, tracked in the roadmap: a broker that accepts a message
and then loses it while every worker keeps running is recovered only at the
next worker start (ADR 0006).

| Check | Result |
|---|---|
| Python suite (backend + bot + MCP + training, SQLite) | 479 passed, 4 skipped, 1 deselected (`gpu_optional`); branch coverage 85.98 % |
| Property-based tests | 6 properties, stable across four seeds |
| Playwright E2E (production build, Edge) | 4 passed |
| Static analysis | ruff check/format, mypy (backend, bot, MCP): clean |
| Web | ESLint, tsc, catalogue parity (199 keys), `next build` |
| Dependencies | `pip-audit`: no known vulnerabilities; `npm audit`: 0 |

## Phase 4 — second review round (1.10.0, observed)

Review of `main @ fda19c8` (v1.9.1) on branch
`fix/quota-race-and-api-hardening` (PR #64). Same rule as Phase 3: each
finding was reproduced first, and each fix ships with a regression test.

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| SEC-16 | High | Concurrent `POST /v1/audio/transcriptions` requests all passed the allowance check because usage was recorded only on success; reproduced: two concurrent 50 s requests on a 1-minute allowance both returned 200 (1.67 of 1 minutes used) | `api/routes_openai.py`, `core/quota.py` | Fixed (41d8b39) — charge under the lock, refund on failure |
| OPS-10 | Medium | Inline transcriptions run in the request thread pool every synchronous route shares; unbounded concurrency could starve the whole API | `api/routes_openai.py`, `config.py` | Fixed (41d8b39) — `INLINE_MAX_CONCURRENCY`, 429 + `Retry-After` |
| SEC-17 | Medium | No API response carried `Cache-Control` or `nosniff`: the sign-in token, transcripts and the account export were cacheable (reproduced on `/auth/login`, `/quota`, `/account/export`) | `api/security_headers.py`, `main.py` | Fixed (d013285) |
| COR-14 | Medium | The job list had no paging: jobs beyond the newest 100 (dashboard) or 200 (API) were unreachable except through search | `api/routes_jobs.py`, `api/pagination.py`, dashboard, MCP | Fixed (f33c234, 1534aa5, 013a4f7) — keyset cursor, E2E with 31 jobs |
| BOT-06 | Medium | The notifier retried a chat that blocked the bot every 5 s for six hours with a traceback each time, ignored `retry_after`, re-sent already delivered chunks after a partial failure, and flooded chats with a dozen messages for long transcripts | `bot/sokhan_bot/notify.py`, `store.py` | Fixed (70283d1) |
| OPS-11 | Medium | The image installed open dependency ranges at build time: two builds of one commit could ship different FastAPI/Starlette/SQLAlchemy versions, and nothing verified artifact hashes | `backend/Dockerfile`, `backend/requirements.txt`, CI | Fixed (1193af8) — hash-pinned lock, `pip check`; verified in the CI compose job |

| Check | Result |
|---|---|
| Python suite (backend + bot + MCP + training, SQLite) | 505 passed, 4 skipped, 1 deselected (`gpu_optional`); branch coverage 86.47 % |
| Playwright E2E (production build, Edge) | 5 passed |
| Static analysis | ruff check/format, mypy (backend, bot, MCP): clean |
| Web | ESLint, tsc, catalogue parity (202 keys), `next build` |
| Dependencies | `pip-audit` (environment and the image lock): no known vulnerabilities; `npm audit`: 0 |
| Image | CI compose job: hash-verified install, `pip check` clean, stack ready |

## Phase 5 — code-scanning triage (1.10.1, observed)

Every alert open in the Security tab on `main @ 018c92b` (v1.10.0) was
triaged by tool: 97 Trivy, 6 CodeQL, 24 OpenSSF Scorecard. Dispositions
follow SECURITY.md: fix, dismiss with a written justification, or track.

| ID | Sev | Finding | Files | Status |
|---|---|---|---|---|
| SEC-18 | High | The web runtime image shipped the npm CLI and its bundled dependencies (tar, cross-spawn - one CRITICAL - brace-expansion, ...): all 49 Trivy findings on the image, none used at runtime | `web/Dockerfile` | Fixed (09b978c) |
| SEC-19 | High | The API image shipped OpenSSL 3.5.9 (13 CVEs, 2 HIGH, reported for three packages), zstd (HIGH), shadow and pip 25.0.1 although fixes were published | `backend/Dockerfile` | Fixed (09b978c) — Debian security updates at build, pip removed |
| SEC-20 | Medium | Gradio demo: every request wrote its SRT to one fixed path in the shared temp dir (concurrent visitors could download each other's subtitles); the audio path was opened unchecked (CodeQL py/path-injection) | `space/gradio/` | Fixed (6b0adff) — tests in `space/gradio/tests` |
| SEC-21 | Low | `check_demo_ui.js` executed a generated module from a predictable path in the shared temp dir (CodeQL js/insecure-temporary-file) | `space/check_demo_ui.js` | Fixed (6b0adff) |
| COR-15 | Medium | Connect codes pasted with stray whitespace or in upper case were rejected (401); arbitrary strings reached `Set-Cookie` after lookup (CodeQL py/cookie-injection) | `api/routes_auth.py` | Fixed (49eef63) |
| OPS-12 | Medium | Five workflows granted write scopes at the top level (Scorecard Token-Permissions) | workflows | Fixed (1b9460c) |
| OPS-13 | Low | Unpinned installs in jobs holding a secret or testing the shipped set; a pyarrow floor OSV rates vulnerable; SECURITY.md without links (Scorecard) | workflows, lock files, `SECURITY.md` | Fixed (a0ebe99, 455497f) |
| — | — | CodeQL #36 (SHA-256 of random 256-bit API tokens) and #34 (the httpOnly session cookie) | `auth.py`, `api/routes_auth.py` | Dismissed as false positives with justification |

Left for the maintainer: Scorecard Code-Review (needs a second reviewer),
CII-Best-Practices (needs a bestpractices.dev registration), Maintained
(the repository is younger than 90 days) and Fuzzing.

Measured after the 1.10.1 release (Docker rescan, Scorecard and CodeQL
on `main`):

| Check | Result |
|---|---|
| Open code-scanning alerts | 127 → 4 (the maintainer-only Scorecard items above) |
| Trivy | all 97 image findings fixed by the rebuilt images |
| CodeQL | 6 → 0: two fixed in code (path injection, temp file), four dismissed as false positives with justification (#34, #35, #36, #37) |
| Scorecard | Token-Permissions, Vulnerabilities and Security-Policy fixed; Pinned-Dependencies 6 → 8, the six remaining deliberate installs dismissed with a link to SECURITY.md |
| CI on the release | Python 3.10–3.12, PostgreSQL and E2E on hash-pinned installs, Compose with both rebuilt images, CodeQL: green |
| Space sync | run manually after the huggingface-hub 2.5 bump: published a new Space commit |

Dependabot's follow-up PRs were triaged the same day: setup-node 7.2,
packaging 26.4 and huggingface-hub 2.5 merged (the latter after checking
the sync script's API against 2.x and running the sync); python-dateutil
3.0 (Celery requires < 3 - the hash-locked install is unresolvable),
ESLint 10 and eslint-config-next 16 (part of the Next.js 16 migration)
closed with explanations and ignored as majors in `.github/dependabot.yml`.


## Phase 6 — recovery gap and framework major (1.11.0, observed)

| ID | Severity | Finding | Where | Status |
|---|---|---|---|---|
| COR-16 | Medium | A message the broker accepted and then lost while every worker kept running stayed queued (holding the user's monthly reservation) until the next worker restart; re-publishing naively would duplicate a legitimate backlog every period | `worker/tasks.py` | Fixed (1988745) — periodic sweep with a compare-and-set on `published_at`, 13 tests incl. concurrent sweepers, claim race and broker outage |
| OPS-14 | Medium | `sokhan_queue_oldest_job_age_seconds` counted from `created_at`: retrying a week-old failed job reported 604 800 s and fired the documented `> 900` alert | `observability.py` | Fixed (1988745) — `queued_at`; regression test fails on the old code |
| WEB-06 | Low | Theme toggle copied DOM state into React state inside an effect (extra render per mount), found by the React Compiler rules of eslint-config-next 16 | `components/theme-toggle.tsx` | Fixed (23a28f8) — `useSyncExternalStore`, E2E test |
| OPS-15 | Low | Dashboard on Next.js 15 with an eslintrc compatibility bridge | `web/` | Fixed (77b760d) — Next.js 16.5.1, native flat config; ESLint 10 blocked upstream (bundled plugins declare peer `eslint <= 9`) |

Measured for the Next.js 16 migration (same machine and code; first-load
excludes the `nomodule` polyfills modern browsers skip):

| Metric | Next.js 15.5.29 | Next.js 16.5.1 |
|---|---|---|
| `next build` | 41.8 s | 11.8 s |
| Client JavaScript, all chunks | 969 KB (303 KB gzip) | 677 KB (212 KB gzip) |
| Standalone server (web image payload) | 58.2 MB | 25.3 MB |
| First-load JavaScript, `/fa/jobs` (gzip) | ~130 KB | ~159 KB |

Verification: backend 452 passed, 4 skipped (ruff, mypy clean); Playwright
6/6 on the Next.js 16 build; CI green on both PRs (#73, #74) including
PostgreSQL and the Compose job that builds both images.

## Phase 7 — fuzzing (1.11.1, observed)

| ID | Severity | Finding | Where | Status |
|---|---|---|---|---|
| COR-17 | Low | Upload names were not always NFC: an unsafe character between a letter and its combining mark was removed after normalization, so the stored name changed when cleaned again (the Hypothesis property claiming stability never generated such an input) | `core/filenames.py` | Fixed (34e66d3) — found by Atheris from an empty corpus in ~12 s (164 000 inputs); seeds + unit test |
| OPS-16 | Low | No fuzzing of the parsers of untrusted input (Scorecard Fuzzing 0/10) | `backend/fuzz/`, `.github/workflows/fuzz.yml` | Fixed (a428879) — six targets with contracts, 2 min/target on PRs, 10 min weekly, hash-pinned Atheris |
| OPS-17 | Medium | `main` required no passing checks before merge; admins could bypass | branch protection | Fixed — 10 required checks (strict), PR required, conversation resolution, enforced for admins |

Fuzzing measured on the fixed code (WSL, 3 minutes per target): filenames
2.6 M inputs, cursor 9.4 M, exports 611 k, docx 3.7 k, text 338 k,
webhooks 2.35 M, no failures; CI on PR #78 ran all six for 2 minutes each,
green.

## Phase 8 — browser review of the public surfaces (1.11.2–1.12.0, observed)

Both public sites and every sign-in flow were exercised in Edge with
Playwright (16 checks: sign-up validation, session cookie, sign-out,
guarded pages, wrong password, duplicate email, connect codes, lockout,
RTL, phone width).

| ID | Severity | Finding | Where | Status |
|---|---|---|---|---|
| SEC-22 | Medium | Account deletion verified the password with no throttle: a stolen session cookie could guess the password indefinitely | `api/routes_account.py` | Fixed (#85) — shared throttled re-check; test fails on the old code |
| WEB-07 | Medium | A locked-out user saw only "Something went wrong", inviting more attempts | `login/page.tsx` | Fixed (#82, #84) — explains the pause and its length in the locale's digits; `Retry-After` exposed via CORS |
| WEB-08 | Low | The live demo logged two 401 errors per visit while probing for an unpublished model | `space/demo.js` | Fixed (#81) — probes the Hub model index; live console empty |
| WEB-09 | Low | No way to change a password | API, account page | Added (#85) |
| OPS-18 | Low | Releases carried no verifiable assets (Scorecard Signed-Releases: no data) | `release.yml` | Fixed (#87) — source archive + Sigstore provenance |
| OPS-19 | Low | Local E2E runs were flaky (two workers, one SQLite file) | `playwright.config.ts` | Fixed (#85) — one worker; 20/20 with `--repeat-each 2` |

Measured: backend 477 passed, 4 skipped; Playwright 10 tests, 20/20 runs;
OpenSSF Scorecard 7.6 before the ruleset and signed releases.

