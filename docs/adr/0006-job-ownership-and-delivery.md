# ADR 0006: The database row owns the job, the broker only delivers it

- Status: accepted
- Date: 2026-12-07 (records decisions shipped in 1.6.0, 1.9.1 and 1.11.0)

## Context

A transcription can run for many minutes, and the worker can die halfway
(OOM on a long file, a container restart). Celery with `acks_late` redelivers
such messages, Redis without persistence can lose them, and startup recovery
re-enqueues work. Each of these can deliver the same job twice. The opposite
failure exists too: the API can commit a job row and then fail to publish it.

## Decision

1. **Single owner by compare-and-set.** `claim_job` is one conditional
   `UPDATE ... WHERE status = 'queued' OR (status = 'processing' AND the
   heartbeat is stale)`. Exactly one caller sees `rowcount = 1`; duplicates
   return without running the pipeline.
2. **Heartbeat.** Every progress write (about once per second) refreshes
   `heartbeat_at`. A job whose heartbeat is older than `JOB_STALE_SECONDS`
   (default 1800) may be taken over.
3. **Poison-job cap.** `attempts` counts claims; past `JOB_MAX_ATTEMPTS` the
   job fails with an explanation instead of crash-looping a worker.
4. **Recovery.** Worker start (and API start in inline mode) re-enqueues
   queued and stale jobs; the claim makes that safe. Since 1.11.0 a
   running Celery worker also sweeps every `JOB_SWEEP_INTERVAL_SECONDS`
   and republishes orphaned jobs whose `published_at` is older than
   `JOB_STALE_SECONDS`. The sweeper first moves `published_at` with a
   compare-and-set `UPDATE` (still orphaned, still old); only the caller
   that wins publishes, so several workers sweeping together publish a job
   once, and a long legitimate backlog is republished at most once per
   `JOB_STALE_SECONDS` instead of every period. A failed publish restores
   the previous timestamp so the next pass tries again. `queued_at`
   (upload or retry time) is kept apart from `published_at` so the
   queue-age metric is not reset by sweeps and not inflated by retries.
5. **Compensation when publishing fails (1.9.1).** If the broker is
   unreachable after the row is committed, the API deletes the row only if
   it is still `queued` (compare-and-delete), removes the stored audio and
   answers `503` with `Retry-After`. If a worker already claimed the job, the
   message evidently arrived and the upload stands. A failed retry is put
   back to `failed` the same way.
6. **One final commit.** Segments, text, search key, usage record and the
   `completed` status are written in one transaction; usage is never
   recorded for a failed job.

## Consequences

- Processing is at-least-once with single ownership: a duplicate delivery
  never runs concurrently with the owner; a crashed worker's job restarts
  from the beginning once its heartbeat is stale.
- Queued jobs reserve their duration against the monthly allowance, so a
  job that can never run must not stay queued; (5) guarantees that for
  publish failures.
- A broker that accepts a message and then loses it while every worker
  keeps running is healed by the sweep within `JOB_STALE_SECONDS` plus one
  sweep interval (35 minutes by default), not at the next worker start.
- A job that legitimately waits longer than `JOB_STALE_SECONDS` behind a
  backlog receives one duplicate message per `JOB_STALE_SECONDS`; the
  claim turns it into a no-op. Inline mode has no broker to lose messages
  and runs no sweep.
