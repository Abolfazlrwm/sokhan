# Troubleshooting

Symptoms, the likely cause and the fix. Most answers start with
`GET /readyz` (which dependency is down) and the API/worker logs (`make
logs`); quote the `X-Request-ID` of a failing response to find its log lines.

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Uploads answer **503 "upload storage is unavailable"** | `DATA_DIR` is not writable (root-owned volume, full disk) | `chown -R 1000:1000` the volume, free disk space; `/readyz` shows `storage: unavailable` until fixed |
| API exits at startup with **"database schema is at revision …"** | `AUTO_MIGRATE=false` and the schema is older than the release | run `sokhan migrate` (or `make migrate`), or set `AUTO_MIGRATE=true` |
| **"refusing to guess its schema"** at startup | the database holds some Sokhan-like tables but not a complete schema | point `DATABASE_URL` at the right database; restore from backup if tables were dropped by hand |
| Jobs stay **queued** | no worker running, or Redis lost its queue on restart | `docker compose ps worker`; queued jobs are re-enqueued when a worker starts and by the worker's periodic sweep (`JOB_SWEEP_INTERVAL_SECONDS`) once they were last published more than `JOB_STALE_SECONDS` ago; `sokhan recover-jobs` does it immediately |
| A job stays **processing** after a crash | the worker died mid-job | it is taken over automatically once its heartbeat is older than `JOB_STALE_SECONDS` (default 30 min) |
| Job failed with **"the worker stopped repeatedly…"** | the file kills the worker (usually out of memory) | give the worker more RAM, use the default engine (`ENGINE=tinyasr`) or a smaller `WHISPER_MODEL_SIZE`, or split the recording |
| Jobs fail with **"ENGINE=tinyasr needs TINYASR_LIBRARY…"**; the API logs that the library is not a file | the API or worker runs outside the image, without TinyASR's library | build it with `backend/scripts/build_tinyasr.sh` and set `TINYASR_LIBRARY`, or set `ENGINE=whisper` |
| A TinyASR download fails with **"… has SHA-256 …, expected …"** | the file fetched at the pinned commit is not the one the Hub lists (a corrupt cache or an intercepting proxy) | delete the file from the Hugging Face cache under `HF_HOME` and retry |
| `POST /v1/audio/transcriptions` answers **422 "this server's engine transcribes auto, en, fa…"** | TinyASR decodes only Persian and English | send `fa`, `en` or `auto`, or run `ENGINE=whisper` |
| No line is ever marked **needs review** | the default engine (TinyASR) reports no confidence | set `ENGINE=whisper` |
| Job failed with **`file_too_long`** | the audio is longer than its metadata claimed and exceeds the plan | upload the real file length; pro plans allow longer files |
| Upload answers **402 `quota_exceeded`** with minutes remaining | queued/running jobs reserve their minutes; the new file does not fit | wait for running jobs, or grant a plan via the admin API |
| **429** on sign-in from a new browser | too many failed attempts for that email from untrusted devices | wait `LOGIN_FAILURE_WINDOW_SECONDS`; browsers that signed in before are not blocked, and a password reset by email lifts the lockout |
| No "forgot password" link on the sign-in page | the server sends no email (`SMTP_HOST` empty) | configure SMTP ([deployment §7](deployment.md#7-email-password-reset-and-verification)) |
| Reset or verification emails never arrive | wrong SMTP settings, the relay refuses the sender, or the mail landed in spam | run `sokhan send-test-email you@example.com` and read its error; the API logs `could not send ...` for each failure; set `MAIL_FROM` to an address the relay may send as (SPF/DKIM) |
| Links in the emails point at `localhost` | `WEB_BASE_URL` is not set on the API | set it to the public dashboard origin and restart the API |
| API refuses to start: **"SMTP_SECURITY=none would send …"** | credentials configured for an unencrypted connection | use `SMTP_SECURITY=starttls` (587) or `ssl` (465) |
| Upload answers **403 `email_unverified`** | `REQUIRE_VERIFIED_EMAIL=true` and the address is not confirmed | open the emailed link, or resend it from the upload page |
| Telegram bot says the file is **over 20 MB** | Telegram's Bot API download limit | upload through the dashboard instead |
| Dashboard cannot reach a separately hosted API | CSP `connect-src` and CORS only allow the configured origins | build the web image with `NEXT_PUBLIC_API_BASE` set and list the dashboard in `SOKHAN_CORS_ORIGINS` |
| Retry answers **410** | the recording was removed (deleted job or `AUDIO_RETENTION_DAYS`) | upload the file again |
| `/metrics` answers **404** / **401** | metrics are off by default / a token is set | `METRICS_ENABLED=true`; send `Authorization: Bearer $METRICS_TOKEN` |
| WER differs between two benchmark runs | the fixture is 37 short clips; differences of a few points are still noise | compare with `benchmarks/stats.py --compare`; an interval containing 0 is inconclusive |
