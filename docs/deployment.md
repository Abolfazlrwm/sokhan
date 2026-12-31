# Deploying Sokhan

A production-minded guide for self-hosters. The compose file in
`deploy/docker-compose.yml` is the reference topology: Postgres, Redis, the
API, one Celery worker and the dashboard. Everything below works with the
prebuilt GHCR images or a local build.

## 1. Configure

```bash
cp .env.example deploy/.env
```

Set at least:

| Variable | Why |
| --- | --- |
| `POSTGRES_PASSWORD` | required; compose refuses to start without it |
| `SOKHAN_CORS_ORIGINS` | your public dashboard origin, only if the API is served on its own host |
| `WEBHOOK_SIGNING_SECRET` | sign job-completion webhooks |
| `ADMIN_API_KEY` | enables the plan-grant admin API (leave empty to disable it) |
| `BOT_API_SECRET` / `TELEGRAM_BOT_TOKEN` | only for the Telegram bot ([§9](#9-telegram-bot)) |
| `DEVICE_COOKIE_SECRET` | optional; otherwise a key is generated in the data volume |
| `WEB_BASE_URL` | the public dashboard origin; emailed links point at it |
| `SMTP_HOST` … `MAIL_FROM` | optional; enables password reset and email verification ([§7](#7-email-password-reset-and-verification)) |
| `AUDIO_RETENTION_DAYS` | delete recordings of finished jobs after N days (privacy); 7 by default, 0 keeps them |
| `ENGINE` | `tinyasr` (default), TinyASR's 34.2 MiB Persian pack, decodes Persian and English; `whisper` downloads the 825 MB Whisper model, also decodes other languages and flags uncertain lines for review. Accuracy, speed and memory of both are in the README; an upgrade from a release that defaulted to Whisper switches engines unless this is set |

Every variable is documented inline in `.env.example`.

## 2. Start

```bash
docker compose -f deploy/docker-compose.yml up -d        # or: make up
```

The API migrates the database on startup (`AUTO_MIGRATE=true`); the worker
and the dashboard wait until the API reports ready. The first transcription
downloads TinyASR's Persian pack and Silero VAD (with `ENGINE=whisper`, the
Whisper model) into the `sokhan-data` volume; the first English job adds the
`en-fa` pack and the first `auto` job tinylid. At the pinned commit each file
is checked against the SHA-256 the Hub lists. The API image ships TinyASR's
library; to run the API or the worker outside it, build the library with
`backend/scripts/build_tinyasr.sh` and set `TINYASR_LIBRARY`, or set
`ENGINE=whisper`. The API logs an error at startup when the library is
missing.

## 3. Put TLS in front

Expose only the dashboard (port 3000) through a reverse proxy that
terminates TLS and forwards `X-Forwarded-Proto`; the dashboard proxies
`/api/*` to the API inside the compose network, so the session cookie is
first-party and gets the `Secure` attribute automatically
(`AUTH_COOKIE_SECURE=auto`). Example (Caddy):

```text
sokhan.example.com {
    reverse_proxy 127.0.0.1:3000
}
```

Publish the API port (8000) only if API clients, the MCP server or the bot
run outside the compose network — and then behind the same TLS proxy.

**Upload size.** `MAX_UPLOAD_MB` (default 200) is enforced by the API and is
also a build argument of the web image, because the dashboard forwards
uploads through its own `/api` proxy: Next.js caps proxied request bodies at
`experimental.proxyClientMaxBodySize` (`middlewareClientMaxBodySize` before
Next.js 16), and before 1.9.1 that cap was
the framework default of 10 MB, so larger uploads from the dashboard hung.
The compose file passes the same value to both images; prebuilt web images
use 200. The dashboard server keeps a proxied upload in memory while it
forwards it (measured: about +23 MB of working set for a 22 MB upload), so
with a much larger limit or many concurrent uploads, route `/api/` straight
to the API in the TLS proxy instead, for example with Caddy:

```text
sokhan.example.com {
    handle_path /api/* {
        reverse_proxy 127.0.0.1:8000
    }
    handle {
        reverse_proxy 127.0.0.1:3000
    }
}
```

This needs the API port published on the host (see above); the session
cookie stays first-party because the browser still talks to one origin.

## 4. Health, readiness and metrics

| Endpoint | Use |
| --- | --- |
| `GET /healthz` | liveness: the process answers |
| `GET /readyz` | readiness: database on the current schema, storage writable, broker reachable; 503 names the failing dependency |
| `GET /metrics` | Prometheus (`METRICS_ENABLED=true`, optional `METRICS_TOKEN`) |

Useful alerts on `/metrics`:

- `sokhan_queue_oldest_job_age_seconds > 900` — the worker is down or overloaded
  (measured from when a job was queued or last retried)
- `increase(sokhan_jobs{status="failed"}[1h]) > 5` — something breaks transcriptions
- `histogram_quantile(0.95, rate(sokhan_http_request_duration_seconds_bucket[5m]))` — API latency

Set `LOG_FORMAT=json` (and `ACCESS_LOG=true`) to ship structured logs; every
line carries the `request_id` echoed in the `X-Request-ID` response header.

## 5. Scale the work

Transcription is CPU-bound and runs in the worker. Add workers before
adding API replicas:

```bash
docker compose -f deploy/docker-compose.yml up -d --scale worker=3
```

Jobs are claimed atomically and heartbeat while they run, so a worker that
dies (OOM, redeploy) hands its job to another one after `JOB_STALE_SECONDS`;
a file that crashes workers repeatedly is failed after `JOB_MAX_ATTEMPTS`.
Every worker also sweeps for jobs the broker lost every
`JOB_SWEEP_INTERVAL_SECONDS` (default 5 min): a job still queued and last
published more than `JOB_STALE_SECONDS` ago is published again, exactly
once across all workers.
Several API replicas are safe too: migrations serialise on a Postgres
advisory lock.

The OpenAI-compatible `POST /v1/audio/transcriptions` is the exception: it
transcribes inside the API process, in the thread pool every synchronous
route shares. `INLINE_MAX_CONCURRENCY` (default 2, per API process) caps
how many run at once; further requests get `429` with `Retry-After`. Raise
it only with CPU to spare, and point long recordings at `POST /jobs`.

## 6. Back up and upgrade

Back up before every upgrade:

```bash
docker compose -f deploy/docker-compose.yml exec postgres \
  pg_dump -U sokhan sokhan | gzip > sokhan-$(date +%F).sql.gz
docker run --rm -v deploy_sokhan-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/sokhan-data-$(date +%F).tgz /data/audio
```

Then pull and restart; the schema upgrades itself:

```bash
docker compose -f deploy/docker-compose.yml pull
docker compose -f deploy/docker-compose.yml up -d
```

To run migrations as a separate step instead, set `AUTO_MIGRATE=false` and
run `make migrate` (`sokhan migrate` inside the api container) before
starting the new API; it refuses to serve an outdated schema.

## 7. Email: password reset and verification

Without email the dashboard simply hides "forgot password" and the
verification notice. Point Sokhan at any SMTP relay to turn them on:

```dotenv
WEB_BASE_URL=https://sokhan.example.com     # links in the emails point here
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_SECURITY=starttls                     # or ssl on port 465
SMTP_USERNAME=no-reply@example.com
SMTP_PASSWORD=...
MAIL_FROM=Sokhan <no-reply@example.com>
```

Then check the settings from the api container:

```bash
docker compose -f deploy/docker-compose.yml run --rm api sokhan send-test-email you@example.com
```

What users get:

- **Forgot password** on the sign-in page mails a link that works for
  `PASSWORD_RESET_TTL_MINUTES` (30) and only once. Using it signs every
  other browser and API token out, signs this browser in, and lifts a login
  lockout on the address.
- **Address verification**: sign-up mails a confirmation link (valid
  `EMAIL_VERIFICATION_TTL_HOURS`, 48); the upload and account pages offer to
  resend it. With `REQUIRE_VERIFIED_EMAIL=true`, uploads wait for it, so
  nobody multiplies the free tier with throwaway addresses. Telegram
  accounts are exempt. Existing accounts start unverified.
- **Security notice**: every password change mails the owner, with a reset
  link in case it was not them.

Safety properties: links are HMAC-signed and stateless (nothing to leak from
the database), a reset link dies with any password change, links never take
their host from the request, the token travels in the URL fragment (never
in logs or `Referer`), "forgot password" answers the same for unknown
addresses, and one address receives at most `MAIL_MAX_PER_ADDRESS_PER_HOUR`
(3) emails. `SMTP_SECURITY=none` is for a relay on the same host or private
network only; the API refuses to start if that would send credentials in
plain text, or if `REQUIRE_VERIFIED_EMAIL=true` has no way to send mail.

For development, `MAIL_BACKEND=file` writes every message as an `.eml`
file into `DATA_DIR/mail-outbox` instead of sending it.

## 8. Operator commands

Inside the api container (`docker compose ... run --rm api sokhan <command>`):

| Command | What it does |
| --- | --- |
| `sokhan migrate` | upgrade the schema to the current head |
| `sokhan stats` | jobs by status, accounts, transcribed hours (JSON) |
| `sokhan purge-audio [--dry-run]` | apply `AUDIO_RETENTION_DAYS` now |
| `sokhan recover-jobs` | re-enqueue queued and stalled jobs (after losing Redis) |
| `sokhan send-test-email ADDRESS` | send one message with the configured email settings |

## 9. Telegram bot

The bot transcribes voice messages, audio and video files sent to it, on
the account of the Telegram user who sent them (created on first use, with
the free plan's limits).

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its
   token.
2. In `deploy/.env`, set `TELEGRAM_BOT_TOKEN` and a long random
   `BOT_API_SECRET` (`openssl rand -hex 32`). The API refuses Telegram
   logins without the secret.
3. Start the stack with the bot's profile:

```bash
docker compose -f deploy/docker-compose.yml --profile telegram up -d
```

The bot polls Telegram, so it needs outbound HTTPS but no public address or
webhook. Each user's API token is kept in the `bot-data` volume; without it
the bot signs the user in again on the next message, on the same account.

Without a server, [`bot/space/`](../bot/space/README.md) runs a reduced bot
on a free Hugging Face ZeroGPU Space: the Whisper engine on a GPU slot,
files of up to five minutes, no accounts, history or stored audio. The *Bot
Space* workflow publishes it and, once the repository has a
`TELEGRAM_BOT_TOKEN` secret, registers its webhook with Telegram. Telegram
refuses polling while a webhook is set, so before moving the same bot to a
server, remove the Space's webhook:
`curl "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/deleteWebhook"`.

See [troubleshooting.md](troubleshooting.md) when something does not work.
