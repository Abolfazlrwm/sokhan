# ADR 0006: The database row owns the job, the broker only delivers it

- Status: accepted
- Date: 2026-12-07 (records decisions shipped in 1.6.0 and 1.9.1)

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
   queued and stale jobs; the claim makes that safe.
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
- Not covered: a broker that accepts a message and then loses it while
  every worker keeps running is only healed at the next worker start. A
  periodic sweep would close that gap; see `docs/ROADMAP.md`.
