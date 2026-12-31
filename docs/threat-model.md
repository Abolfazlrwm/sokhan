# Threat model

A STRIDE review of the self-hosted product: the API, the worker, the
dashboard, the Telegram bot and the MCP server. Every control names the code
that implements it and the test that holds it in place. Reviewed for 1.10.0;
report vulnerabilities as described in [SECURITY.md](../SECURITY.md).

## Assets and trust boundaries

| Asset | Where it lives | Why it matters |
| --- | --- | --- |
| Recordings | `DATA_DIR/audio/<job id>.<ext>` | Voices of people who may not have consented to more than the transcription |
| Transcripts, corrections, summaries | PostgreSQL `jobs`, `segments` | Often the most sensitive text a user owns |
| Credentials | `users.password_hash` (scrypt), `users.token_hash` (SHA-256), session cookie, bot store | Full account access |
| Server secrets | `BOT_API_SECRET`, `ADMIN_API_KEY`, `WEBHOOK_SIGNING_SECRET`, `METRICS_TOKEN`, device-cookie key | Impersonation of the bot, admin or webhooks |

Boundaries: browser ↔ web/API (internet), bot and MCP server ↔ API (bearer
tokens), API ↔ PostgreSQL/Redis (private compose network: only the API and
web ports are published), worker → webhook receivers and the optional LLM
endpoint (outbound, internet).

## STRIDE

| Threat | Control | Code | Evidence |
| --- | --- | --- | --- |
| **S**poofing a user | scrypt (N=2¹⁴, r=8, p=1, per-user salt); 256-bit random API tokens stored only as SHA-256; httpOnly session cookie, `SameSite=Lax`, `Secure` behind HTTPS | `sokhan/auth.py`, `api/routes_auth.py` | `test_auth_flow.py`, `test_cookie_session.py` |
| Spoofing via CSRF | Cookie-authenticated writes need `X-CSRF-Token` = HMAC of the session token | `api/deps.py` | `test_cookie_session.py` |
| Spoofing the bot, admin or metrics scraper | Shared secrets compared in constant time over bytes; the bot and admin surfaces are disabled (503) until configured | `auth.secrets_equal`, `api/deps.py` | `test_hostile_input.py` |
| Account squatting of bot users | Sign-up refuses the synthetic `@telegram.sokhan.local` domain | `api/routes_auth.py` | `test_auth_flow.py` |
| **T**ampering with webhooks | HMAC-SHA256 over `timestamp.body`, 5-minute replay window, unique `delivery_id` | `core/webhooks.py` | `test_webhooks.py` |
| Lost updates on transcripts | Corrections claim a revision with one conditional UPDATE (`expected_revision`) | `api/routes_jobs.correct_segment` | `test_transcript_review.py`, E2E two-tab test |
| Path tricks through file names | Stored files are named after the job id with an allow-listed extension; the client name is only a cleaned, bounded display name | `core/audio.upload_path`, `core/filenames.py` | `test_filenames.py`, `test_properties.py` |
| **R**epudiation | Request id on every response and log line, JSON logs, a usage record per completed job | `observability.py`, `core/quota.py` | `test_observability.py`, `test_quota.py` |
| **I**nformation disclosure across accounts | Every job lookup is scoped to its owner; foreign ids are 404, not 403 | `api/routes_jobs._get_owned_job` | `test_jobs_api.py` |
| Disclosure in errors | Validation errors report location and reason, never the submitted value; worker failures expose a generic message while the traceback stays in the log | `main.validation_error_body`, `worker/pipeline.public_error` | `test_hostile_input.py`, `test_upload_limits.py` |
| Server-side request forgery | Webhooks only to public addresses: DNS resolved and the vetted IP connected to, no redirects, no proxies | `core/webhooks.py` | `test_webhooks.py` |
| Dashboard framing, sniffing, leaking referrers | CSP `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` | `web/next.config.mjs` | E2E security-headers test |
| Tokens and transcripts kept by caches | Every API response, errors included, carries `Cache-Control: no-store` and `nosniff` | `api/security_headers.py` | `test_response_headers.py` |
| Tokens at rest in the bot | Store written 0600, fsynced, atomically replaced | `bot/sokhan_bot/store.py` | `bot/tests/test_store.py` |
| Tampered or drifting image dependencies | The API/worker image installs a hash-pinned lock (`--require-hashes`) and fails on `pip check` | `backend/requirements.txt`, `backend/Dockerfile` | CI compose job |
| Retained recordings | `AUDIO_RETENTION_DAYS` (7 days by default) purges finished jobs' audio; self-service export and account deletion | `core/retention.py`, `api/routes_account.py` | `test_privacy.py` |
| Account enumeration by timing | Unknown emails still pay one scrypt evaluation | `api/routes_auth.login` | `test_login_throttle.py` |
| Account takeover through password reset | Stateless HMAC-SHA256 links bound to the random salt of the current password hash (single use, die with any password change), 30-minute lifetime, purpose-separated from verification links; the reset rotates the API token | `core/account_tokens.py`, `api/routes_email.py` | `test_email.py`, E2E email tests |
| Reset-link poisoning and leaks | Links are built from `WEB_BASE_URL`, never the `Host` header; the token rides in the URL fragment (not sent to servers, not in logs or `Referer`) and is wiped from the address bar once read | `api/account_mail.py`, `web/src/lib/link-token.ts` | `test_email.py` |
| Account enumeration and inbox flooding via "forgot password" | Same 202 for every address, mail sent after the response, at most `MAIL_MAX_PER_ADDRESS_PER_HOUR` emails per address | `api/routes_email.forgot_password` | `test_email.py` |
| Mail credentials or header injection | STARTTLS never falls back to plain text, certificates are verified, credentials over plain SMTP refuse to start; `EmailMessage` rejects CR/LF in headers | `core/mail.py` | `test_email.py` |
| **D**enial of service by large bodies | Body cap before parsing (`MAX_UPLOAD_MB` + 1 MB); uploads streamed to disk in 1 MB blocks | `api/body_limit.py`, `core/audio.py` | `test_body_limit.py`, `test_upload_limits.py` |
| Quota evasion | Queued work is reserved and inline work is charged before it runs, so concurrent requests count against each other; caps are re-checked against the decoded length, not the container metadata | `api/limits.py`, `api/routes_openai.py`, `worker/pipeline.allowed_audio_seconds` | `test_quota.py`, `test_upload_limits.py`, `test_openai_endpoint.py` |
| Thread-pool exhaustion by inline transcription | At most `INLINE_MAX_CONCURRENCY` run at once; the rest get 429 + `Retry-After` | `api/routes_openai.py` | `test_openai_endpoint.py` |
| Password guessing and lockout abuse | Per-device throttle (signed device cookie) plus a shared bucket per email: 10 failures per 15 minutes | `core/throttle.py`, `api/routes_auth.py` | `test_login_throttle.py` |
| Poison files | A job that killed its worker twice fails with an explanation instead of crash-looping | `worker/pipeline.process_job` | `test_job_recovery.py` |
| Resource pinning | No row lock or pooled connection is held while uploads are copied or decoded; job lists never load transcripts | `api/routes_jobs.py`, `models.job_list_options` | `test_upload_limits.py`, `test_search.py` |
| **E**levation of privilege | Admin routes need `ADMIN_API_KEY` and are off by default; containers run as non-root users; base images pinned by digest and scanned with Trivy; CodeQL and OpenSSF Scorecard on every change | `api/routes_admin.py`, `backend/Dockerfile`, `web/Dockerfile`, `.github/workflows/` | CI |

## Residual risks

- **One active token per account.** Signing in rotates it and signing out
  revokes it everywhere; there is no per-device session list.
- **Email verification is opt-in.** Without SMTP settings Sokhan sends no
  email and any address can be registered; with them, addresses are
  verified, and `REQUIRE_VERIFIED_EMAIL=true` holds uploads until they are.
  The per-address mail limit lives in process memory, like the login
  throttle.
- **Throttling is per account, not per client.** Only sign-in is
  rate-limited in the API. Put the deployment behind a reverse proxy with
  request limits (see [deployment](deployment.md)).
- **Optional integrations leave the server.** LLM summaries send transcript
  text to the configured endpoint; webhooks are unsigned when
  `WEBHOOK_SIGNING_SECRET` is empty.
- **Redis is unauthenticated** inside the compose network. Keep it off the
  public interface, as the shipped compose file does.
- **A broker that accepts and then loses a message** while workers keep
  running delays that job until the next worker start (ADR 0006, roadmap).
