# Architecture

```mermaid
flowchart LR
    subgraph clients [Clients]
        web["Next.js dashboard<br/>fa/en, RTL-first"]
        bot["Telegram bot"]
        mcp["MCP server<br/>(AI agents)"]
        oai["OpenAI-compatible<br/>clients"]
    end
    web -- "httpOnly cookie + CSRF" --> api
    bot -- "bearer token" --> api
    mcp -- "bearer token" --> api
    oai -- "POST /v1/audio/transcriptions" --> api
    api["FastAPI<br/>auth · jobs · review · exports · quota · search"]
    api -- "SQLAlchemy + Alembic" --> db[("PostgreSQL<br/>users · jobs · segments · usage")]
    api -- "job id" --> redis[("Redis broker")]
    api -- "streamed upload" --> files[("DATA_DIR/audio")]
    redis --> worker["Celery worker<br/>decode → ≤30 s windows cut at pauses<br/>→ TinyASR or faster-whisper → merge → punctuation + polish"]
    worker -- "claim · heartbeat · results" --> db
    files --> worker
    worker -- "HMAC-signed webhook" --> hook["callback_url"]
    worker -. "optional summary" .-> llm["OpenAI-compatible LLM"]
```

A job's life, including the failure paths the code handles explicitly:

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API
    participant D as PostgreSQL
    participant Q as Redis
    participant W as Worker
    C->>A: POST /jobs (multipart audio)
    A->>D: advisory allowance check (no lock), end transaction
    A->>A: stream file to DATA_DIR, probe duration
    A->>D: lock user row, plan cap + allowance incl. reservations, INSERT queued job
    A->>Q: enqueue(job_id)
    alt broker unreachable
        A->>D: DELETE job WHERE status = queued
        A-->>C: 503 + Retry-After (stored audio removed)
    else published
        A-->>C: 201 {id, status: queued}
    end
    Q->>W: deliver job_id (acks_late, redelivered if the worker dies)
    W->>D: claim: UPDATE … WHERE queued OR heartbeat stale
    loop each chunk (progress written about once per second)
        W->>D: progress + heartbeat
    end
    W->>D: segments, text, search key, usage, status = completed (one commit)
    W-->>C: signed webhook, when a callback_url was given
```

## Request flow

1. **Upload.** A client (browser or bot) posts multipart audio to
   `POST /jobs`. An exhausted allowance is refused before any byte is
   stored (an advisory check without a row lock; the transaction ends
   before file I/O). The file is streamed to
   `DATA_DIR/audio/{job_id}.{ext}` and probed; then, holding the user row
   lock, the plan's per-file cap and the monthly allowance (including the
   minutes reserved by queued jobs) decide, the job row is committed and
   its id is published to the broker. If the broker is unreachable the
   upload is undone and the client gets `503` with `Retry-After`. The
   client's file name is only a display name (`core/filenames.py`): path
   components, control and bidi-override characters are removed and it is
   capped at 255 characters; it never reaches the filesystem.
2. **Process.** The worker decodes to mono 16 kHz PCM (PyAV, no external
   ffmpeg) and splits it into windows of at most 30 seconds, the most
   Whisper decodes at once. Each window ends in the longest pause of its
   last 10 seconds (`core/chunking.py::find_pause`: 25 ms frames, level
   smoothed over 200 ms, quiet = at most 10% of the window's speech level),
   so no word is cut in half and the next window starts exactly there;
   only a window without any pause (continuous speech, music, noise) is cut
   at 30 seconds with a 1-second overlap. Each window is transcribed by the
   engine: by default TinyASR (`core/tinyasr.py`, ADR 0012 and 0013), which
   decodes Persian with the `fa` pack and English with `en-fa`, picks one of
   the two with tinylid when the job is in `auto`, cuts the window again at
   its own pauses with Silero VAD and gives one segment per piece; with
   `ENGINE=whisper`, faster-whisper. Then
   the per-chunk segments are merged: chunk-local timestamps become
   file-global, duplicate boundary phrases in an overlap are dropped
   (higher-confidence variant wins), timestamps are clamped to
   `[0, duration]` and no segment starts before the previous one ends, so
   subtitle cues never overlap.

   By default (`STREAMING_DECODE=true`) the decode and the chunking run
   while transcription proceeds: `core/audio.py` streams block-by-block and
   `core/chunking.py::iter_chunks` emits windows from the block stream.
   Peak worker RAM tracks one 30-second window, not the file: a full decode
   holds the whole recording as 16 kHz float32 samples (about 230 MB per
   hour of audio), the streaming path one window and a block buffer.
   Diarization engines that need the whole signal (`energy`, `pyannote`:
   every engine whose `requires_full_audio` is true) automatically take
   the legacy full decode; `test_streaming.py` proves both paths produce
   identical chunks.
3. **Post-process.** When `PUNCTUATION_ENABLED` (default), each merged
   segment passes the rule-based Persian punctuation restoration
   (`core/punctuation.py`): terminal `؟` on question sentences, `.` on
   declaratives, Latin `,`/`;`/`?` mapped to their Persian counterparts and
   spacing fixed around every mark. When `FA_POLISH` (default), the
   orthography polish follows (`core/fa_polish.py`: ZWNJ, Arabic
   look-alikes, split imperatives; spelling only, never rewording). Both
   passes are deterministic. The held-out benchmark decodes without them
   and scores punctuation-free text; the conditions benchmark goes through
   them, as the product does.
4. **Persist.** Merged segments (including the engine's confidence: the
   mean probability of the segment's words, from faster-whisper's word
   timestamps; TinyASR reports none), plain text and a search-normalized
   copy of the text (`normalize_for_search`: `normalize_persian` plus
   punctuation stripping) go to Postgres; usage seconds are appended.
5. **Consume.** Clients poll `GET /jobs/{id}` for progress and fetch
   `GET /jobs/{id}/transcript?format=txt|srt|vtt|json|docx` when done.
   Segments below `LOW_CONFIDENCE_THRESHOLD` are flagged for human review
   in the exports (`⚠` prefix) and the dashboard ("needs review" badge);
   with TinyASR, which reports no confidence, none is.
   Callers that prefer push over poll pass a `callback_url` with the
   upload: when the job completes or fails, the worker POSTs a JSON event
   signed in `X-Sokhan-Signature: t=<unix>,v1=<hex hmac-sha256(secret,
   "<ts>.<body>")>` (Stripe-style; see `core/webhooks.py` and
   `WEBHOOK_SIGNING_SECRET`). Delivery is best-effort and never flips the
   job's final status.

## Storage notes

- With `STREAMING_DECODE=true` (default) the worker never holds the whole
  recording in memory: peak RAM is one 30-second window plus a block
  buffer (see Request flow step 2). The OpenAI-compatible route decodes the
  same way.
  Diarization engines that need the full signal still use the one-shot
  decode.
- Uploaded audio lives on the `sokhan-data` docker volume; exports are
  generated on the fly from segments. The audio of a finished job is
  deleted after `AUDIO_RETENTION_DAYS` (7 by default, `0` keeps it until
  the job is deleted); the purge runs after every job, at worker start and
  at API start in inline mode (`core/retention.py`).

## Speaker diarization

Before chunking, the pipeline runs the configured `DIARIZATION_ENGINE` on the
decoded mono PCM and labels segments by temporal overlap (ADR 0003 defines the
`Diarizer` protocol, ADR 0004 the engines):

| Value | Engine | Labels |
| --- | --- | --- |
| `stub` (default) | no-op | none; the speaker stays empty, as in v1 |
| `energy` | short-time energy VAD plus a two-cluster k-means over log-band features, numpy only | `SPK_1`/`SPK_2`: **acoustic similarity, not verified speaker identity** |
| `pyannote` | `pyannote/speaker-diarization-3.1` pipeline | model-assigned speaker identities |

Diarization is an enhancement, never a dependency: if the selected engine
cannot run (extra not installed, `PYANNOTE_HF_TOKEN` missing, model load or
inference error) the job completes without speaker labels and the reason is
logged. The pyannote engine is gated behind the optional `diarize` extra
(`pip install "backend[diarize]"`), the gated Hugging Face weights and an
operator token; the model is downloaded lazily on first use, so the default
`stub` deployment never touches it.

## Search

`text_normalized` stores `normalize_for_search(text)` (Arabic ي/ك variants
mapped to Persian ی/ک, ZWNJ and tatweel removed, punctuation marks replaced
by spaces so phrase queries match the punctuated transcripts). SQLite falls back to
`ILIKE`; Postgres adds a `pg_trgm` GIN index plus similarity scoring, created
idempotently at startup (`ensure_postgres_search_objects`).

## Quota and plans

Two plans out of the box, tuned through `PLAN_*` environment variables:

| | Free (default) | Pro |
| --- | --- | --- |
| Max file length | 10 min (`PLAN_FREE_MAX_FILE_MINUTES`) | 180 min (`PLAN_PRO_MAX_FILE_MINUTES`) |
| Monthly minutes | 30 (`FREE_MINUTES_PER_USER_PER_MONTH`) | 1200 (`PLAN_PRO_MONTHLY_MINUTES`) |

Enforcement lives in the API layer:

- The **monthly quota** is computed from the `usage_records` table (per
  user, current month). Once the total reaches the plan's allowance,
  uploads and OpenAI-compatible calls return HTTP 402 with code
  `quota_exceeded`, plus the used and remaining minutes in the body.
- The **per-file cap** is checked against the probed audio duration
  before the job is queued; over-cap files return HTTP 402 with code
  `file_too_long`.
- **Work in flight counts.** Queued and processing jobs reserve their
  duration; an inline `POST /v1/audio/transcriptions` is charged in the
  locked transaction before it runs and refunded if it fails. Concurrent
  requests therefore see each other and cannot overrun the allowance
  together.
- **Inline capacity.** At most `INLINE_MAX_CONCURRENCY` (default 2) inline
  transcriptions run at once, because they occupy the request thread pool
  every synchronous route shares; further requests get HTTP 429 with
  `Retry-After` and should use `POST /jobs`.
- A **pro subscription** is a `users.plan` + `plan_expires_at` row
  (Alembic 0004). Expired subscribers fall back to the free limits
  automatically; renewals stack the remaining time on top.
- Operators grant subscriptions with `POST /admin/users/{email}/plan`
  authenticated by `X-Admin-Key` (constant-time comparison; the admin
  surface answers 503 unless `ADMIN_API_KEY` is configured). There is no
  payment gateway: plan changes are an operator decision.

The dashboard and the bot show the same 402 codes (the bot checks a
voice's length against the caller's plan before upload and answers
`/quota` with the current numbers).

## Reliability and operations (1.6–1.7)

- **Schema.** Alembic migrations ship inside the package and run at API
  startup under a Postgres advisory lock; databases created by the pre-1.6
  `create_all()` bootstrap are dated by their columns, stamped and upgraded
  (`sokhan/migrate.py`).
- **Jobs.** A job is claimed with a compare-and-set `UPDATE`, refreshes a
  heartbeat with every progress write and is taken over once the heartbeat
  is stale; Celery acknowledges late and redelivers on worker loss, and an
  attempt cap fails files that crash workers (`worker/pipeline.py`,
  `worker/tasks.py`). Orphaned jobs are published again at worker start
  and by a periodic sweep in the worker that moves `published_at` by
  compare-and-set first, so a message lost by the broker is recovered
  without a restart and a backlog is not republished every period
  (ADR 0006). Queued minutes are reserved against the monthly
  allowance until the job finishes (`core/quota.py`).
- **Limits.** Uploads stream to disk under `MAX_UPLOAD_MB`; the worker
  re-checks the decoded length against the plan, since container metadata
  is uploader-controlled.
- **Observability.** Request ids on every response and log line, JSON logs,
  Prometheus metrics whose job series are read from the database at scrape
  time (`observability.py`); `/readyz` checks the database revision, storage
  and the broker.
- **Privacy.** Audio retention (7 days by default), JSON export and
  self-service account deletion (`core/retention.py`,
  `api/routes_account.py`).
- **Integrations.** `mcp-server/` exposes the REST API to AI agents over the
  Model Context Protocol.

## Human transcript review

Review belongs to the authenticated, self-hosted job path, not the static
browser demo. From a completed job's detail response take the segment's
**1-based** `position` and the job's `transcript_revision`. To change only
that segment, send:

```http
PATCH /jobs/{job_id}/segments/{position}
Content-Type: application/json

{"expected_revision": 0, "text": "امروز به تبریز رفتیم."}
```

Use normal bearer authentication or a first-party session cookie plus
`X-CSRF-Token`. Supply `text: null` explicitly to restore the model text;
omitting the field is not a restore. Text must be nonblank and at most
5,000 characters. Cue whitespace is folded to a single line. The reply is
the updated job detail. Submitting the current text leaves the revision
unchanged. A stale revision returns `409` with `detail.code` equal to
`stale_transcript`: fetch the current job, compare it with the draft, and
submit a deliberate edit against that revision. Never retry blindly.

A conditional update on the completed **owner's** job serializes writers.
The segment, full transcript, normalized search key and summary state are
committed together. Timestamps and speakers do not change. Each edited
segment keeps the originally stored model text (not every intermediate
draft). The recognizer's confidence is retained internally but is not
shown as a score for human-authored words. Normal downloads contain the
effective text; the private account export includes the originals.

If a summary exists, edits hide it rather than silently presenting it as
current; the summary endpoint returns `409 summary_outdated`. Restoring all
cues restores the original summary. Corrections do not bill minutes, send
new callbacks or call an LLM. They are **not** redactions.

## Feature flags

| Flag | Default | Effect when off |
| --- | --- | --- |
| `CELERY_ENABLED` | `true` | Jobs run inline in a daemon thread; no Redis needed |
| `AUDIO_RETENTION_DAYS` | `7` | `0` keeps recordings until their job is deleted |
| `SUMMARY_ENABLED` | `false` | Jobs complete without a summary; no LLM calls |
| `DIARIZATION_ENGINE` | `stub` | Jobs complete without speaker labels; `energy`/`pyannote` opt in (see above) |
| `MAIL_BACKEND` / `SMTP_HOST` | `auto` / empty | No email: the dashboard hides password reset and verification ([deployment](deployment.md#7-email-password-reset-and-verification)) |
| `REQUIRE_VERIFIED_EMAIL` | `false` | Unverified accounts may upload; when on, uploads answer `403 email_unverified` until the address is confirmed |

## The Telegram bot without a server

`bot/space/` runs a reduced bot on a Hugging Face ZeroGPU Space and does
not use the API, the database or Celery. Telegram posts each update to the
Space's `/telegram` route, which answers quick replies in the webhook
response and queues a file for one worker thread. In groups only `/text`
in reply to a recording queues work. If the first two pending recordings
are both short, `/pair` shares one GPU allocation. Otherwise the worker
calls `/lines` for the first file immediately. Both use the Space's
public address with the owner's token, so ZeroGPU charges that account.

The CPU cuts windows independently. `FasterWhisperTranscriber` decodes each
window separately on the GPU. Each recording gets its own merge, timestamps
and polish. The worker validates both returned file hashes before delivery
and edits the status messages into transcripts. Downloads are temporary.

A separate worker sends views and files from a bounded ten-minute RAM cache.
It keeps the merged text before and after polish, timing and line scores.
The review view selects segments, not individual words. Only
the original requester in the same chat can use a callback key. The key
alone never grants access. Deletion invalidates outstanding requests that
have not started sending. A quota refusal offers the browser demo as a
fixed link with no recording attached.

The *Bot Space* workflow uploads the app with `backend/sokhan`, checks
`/pair` on two clips, registers the webhook for messages and callbacks,
sets the menus and descriptions, and checks the bot link on the Space page.
