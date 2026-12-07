"""Transcription pipeline executed by the worker (or inline when Celery is off).

decode -> chunk -> transcribe per chunk -> merge -> punctuation post-pass
-> persist segments and text -> optional summary -> usage record. Any error
flips the job to `failed` with the message stored on the row; a job never
dies silently.

Two decode modes: with `STREAMING_DECODE=true` (default) the audio is
decoded block-by-block while transcription runs, so peak RAM tracks the
30-second window instead of the file length — multi-hour recordings no
longer need RAM proportional to file size. The diarizers need the whole
signal at once, so any engine other than the stub (or an explicitly passed
diarizer) switches to the legacy full decode. Both paths produce the same
chunks (`test_streaming.py` proves it) and the same transcript.

Signed webhooks: when a job carries a callback_url, a completion/failure
event is POSTed after the database session closes, so a slow endpoint can
never hold a transaction open.

Limits are re-checked against the **decoded** audio (audit SEC-03): the
upload route only sees the container's metadata duration, which the uploader
controls. Decoding stops as soon as the real length passes what the user's
plan and remaining allowance admit, and the job fails with a clear reason.

Failure messages stored on the job (and sent in webhooks) are public text:
known rejections keep their explanation, anything unexpected is reported
generically while the full traceback goes to the server log (audit SEC-09).
"""

import logging
import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import av
import numpy as np
from sqlalchemy import and_, delete, or_, update

from sokhan.config import get_settings
from sokhan.core import formats
from sokhan.core.audio import (
    SAMPLE_RATE,
    decode_to_mono_16k,
    iter_mono_16k_blocks,
    probe_duration_seconds,
)
from sokhan.core.chunking import DEFAULT_OVERLAP_SECONDS, Chunk, chunk_samples, iter_chunks
from sokhan.core.merge import merge_chunks
from sokhan.core.persian import normalize_for_search
from sokhan.core.plans import plan_for_user
from sokhan.core.postprocess import postprocess_segments
from sokhan.core.quota import record_usage, reserved_seconds, used_seconds_in_month
from sokhan.core.summary import Summarizer, get_summarizer
from sokhan.core.transcribe import Transcriber, get_transcriber, reports_progress
from sokhan.core.webhooks import build_payload, fire_job_callback
from sokhan.db import session_scope
from sokhan.diarization import Diarizer, SpeakerTurn, get_diarizer, label_segments
from sokhan.models import Job, JobStatus, Segment, User, utcnow

logger = logging.getLogger(__name__)


# Clock for throttling progress writes; a module attribute so tests can
# swap it without patching the process-wide `time.monotonic`.
_progress_clock = time.monotonic

# Slack between the probed (metadata) duration and the decoded one before a
# job is stopped: container estimates (VBR MP3 without a Xing header, odd
# WebM muxers) drift by a few percent on perfectly honest files.
_DURATION_SLACK_SECONDS = 10.0
_DURATION_SLACK_RATIO = 0.05

GENERIC_FAILURE = "transcription failed because of an internal error"
UNDECODABLE_AUDIO = "the audio could not be decoded; the file may be corrupted"


WORKER_LOST = (
    "the worker stopped repeatedly while processing this file; "
    "it may be too long or too large for this server"
)


def claim_job(session: Any, job_id: str) -> bool:
    """Atomically move a job to ``processing``; True if this caller owns it.

    Claimable are queued jobs and processing jobs whose heartbeat is older
    than ``JOB_STALE_SECONDS`` (their worker died). The compare-and-set
    UPDATE makes duplicate deliveries — Celery redelivery with acks_late,
    startup recovery, a lost-and-requeued message — safe: exactly one
    caller wins, everyone else sees rowcount 0.
    """
    now = utcnow()
    stale_before = now - timedelta(seconds=get_settings().job_stale_seconds)
    result = session.execute(
        update(Job)
        .where(
            Job.id == job_id,
            or_(
                Job.status == JobStatus.queued.value,
                and_(
                    Job.status == JobStatus.processing.value,
                    or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < stale_before),
                ),
            ),
        )
        .values(
            status=JobStatus.processing.value,
            heartbeat_at=now,
            attempts=Job.attempts + 1,
            error=None,
        )
        .execution_options(synchronize_session=False)
    )
    session.commit()
    session.expire_all()
    return bool(result.rowcount)


class JobRejectedError(Exception):
    """A job stopped for a reason the user should read verbatim."""


def allowed_audio_seconds(session: Any, job: Job) -> float:
    """The longest decoded audio this job may consume.

    Bounded by the plan's per-file cap and by what is left of the month for
    this job (its own reservation included), but never below the duration
    the upload was admitted with — honest files must not fail here.
    """
    user = session.get(User, job.user_id)
    settings = get_settings()
    if user is None:
        return float("inf")
    plan = plan_for_user(user, settings, utcnow())
    cap = plan.max_file_minutes * 60.0
    others_reserved = reserved_seconds(session, job.user_id) - (job.duration_seconds or 0.0)
    left = (
        plan.monthly_minutes * 60.0
        - used_seconds_in_month(session, job.user_id, utcnow())
        - max(0.0, others_reserved)
    )
    admitted = job.duration_seconds or 0.0
    budget = min(cap, max(admitted, left))
    return budget + max(_DURATION_SLACK_SECONDS, admitted * _DURATION_SLACK_RATIO)


def _too_long(decoded_seconds: float, allowed_seconds: float) -> JobRejectedError:
    return JobRejectedError(
        f"file_too_long: the decoded audio is longer than its metadata claimed "
        f"(over {allowed_seconds / 60:.1f} minutes) and exceeds your plan's limits"
    )


def public_error(exc: BaseException) -> str:
    """The message a user (and a webhook receiver) may see for a failure."""
    if isinstance(exc, JobRejectedError):
        return str(exc)[:1000]
    if isinstance(exc, av.AVError):
        return UNDECODABLE_AUDIO
    return GENERIC_FAILURE


def process_job(
    job_id: str,
    transcriber: Transcriber | None = None,
    summarizer: Summarizer | None = None,
    diarizer: Diarizer | None = None,
) -> str:
    """Run the full pipeline for one job; returns the final status string."""
    callback: dict[str, Any] | None = None
    final_status = JobStatus.failed.value
    with session_scope() as session:
        claimed = claim_job(session, job_id)
        job = session.get(Job, job_id)
        if job is None:
            logger.error("job %s not found", job_id)
            return JobStatus.failed.value
        if not claimed:
            # Finished, failed, or alive in another worker (fresh heartbeat):
            # a duplicate delivery must not run the pipeline twice.
            return job.status
        if job.attempts > get_settings().job_max_attempts:
            # The worker died with this job more than once (OOM, kill):
            # treat the file as poison instead of crash-looping on it.
            job.status = JobStatus.failed.value
            job.error = WORKER_LOST
            session.commit()
            logger.error("job %s abandoned after %d attempts", job_id, job.attempts)
            return JobStatus.failed.value

        engine = transcriber or get_transcriber()
        summarizer = summarizer or get_summarizer()
        speaker_engine = diarizer or get_diarizer()
        settings = get_settings()
        # Streaming decode keeps RAM proportional to the window instead of
        # the file. Whether it is allowed depends on the engine actually
        # built, not just the config: diarizers that need the whole signal
        # (energy, pyannote, test doubles) force the legacy full decode.
        streaming = settings.streaming_decode and not getattr(
            speaker_engine, "requires_full_audio", True
        )

        try:
            turns: list[SpeakerTurn] = []
            decoded_samples = 0
            estimated_duration: float | None = None
            stored_path = job.stored_path  # narrowed once: closures lose mypy narrowing
            allowed_seconds = allowed_audio_seconds(session, job)

            if streaming:
                estimated_duration = probe_duration_seconds(stored_path, allow_full_decode=False)

                def counted_blocks() -> Iterator[np.ndarray]:
                    nonlocal decoded_samples
                    for block in iter_mono_16k_blocks(stored_path):
                        decoded_samples += int(block.size)
                        if decoded_samples / SAMPLE_RATE > allowed_seconds:
                            raise _too_long(decoded_samples / SAMPLE_RATE, allowed_seconds)
                        yield block

                chunk_source: Iterator[Chunk] | list[Chunk] = iter_chunks(
                    counted_blocks(), SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS
                )
                chunk_total: int | None = None
            else:
                samples = decode_to_mono_16k(job.stored_path)
                if len(samples) / SAMPLE_RATE > allowed_seconds:
                    raise _too_long(len(samples) / SAMPLE_RATE, allowed_seconds)
                job.duration_seconds = len(samples) / SAMPLE_RATE
                job.heartbeat_at = utcnow()
                session.commit()
                try:
                    turns = speaker_engine.diarize(samples, SAMPLE_RATE)
                except Exception:
                    # Diarization is an enhancement, never a failure reason.
                    logger.warning(
                        "diarization failed for job %s; continuing without speaker labels",
                        job_id,
                        exc_info=True,
                    )
                chunk_source = chunk_samples(
                    samples, SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS
                )
                chunk_total = len(chunk_source)

            chunk_segments = []
            chunk_starts = []
            last_saved_at = float("-inf")

            # The progress writer's view of the job row. `job` itself is
            # reassigned in the failure path below, so the closure reads a
            # stable alias (and mypy sees a plain Job, not Job | None).
            job_row = job

            def save_progress(value: float) -> None:
                """Persist mid-chunk progress: monotonic, below 100, ~1/s."""
                nonlocal last_saved_at
                value = min(99.0, round(value, 1))
                now = _progress_clock()
                if value <= (job_row.progress or 0.0) or now - last_saved_at < 1.0:
                    return
                job_row.progress = value
                job_row.heartbeat_at = utcnow()
                session.commit()
                last_saved_at = now

            for position, chunk in enumerate(chunk_source, start=1):
                chunk_starts.append(chunk.start)

                def chunk_progress(
                    fraction: float, position: int = position, chunk: Chunk = chunk
                ) -> None:
                    if chunk_total is not None:
                        save_progress((position - 1 + fraction) / chunk_total * 100.0)
                    elif estimated_duration:
                        done = chunk.start + fraction * (chunk.end - chunk.start)
                        save_progress(done / estimated_duration * 99.0)

                if reports_progress(engine):
                    segments = engine.transcribe(  # type: ignore[call-arg]
                        chunk.samples, SAMPLE_RATE, job.language, on_progress=chunk_progress
                    )
                else:
                    segments = engine.transcribe(chunk.samples, SAMPLE_RATE, job.language)
                chunk_segments.append(segments)
                if chunk_total is not None:
                    job.progress = round(position / chunk_total * 100.0, 1)
                elif estimated_duration:
                    job.progress = min(99.0, round(chunk.end / estimated_duration * 99.0, 1))
                else:
                    # No length estimate available (headerless stream): still
                    # monotonic, converging towards 99 until the job ends.
                    job.progress = min(99.0, round(position / (position + 1) * 99.0, 1))
                job.heartbeat_at = utcnow()
                session.commit()

            total_duration = (
                decoded_samples / SAMPLE_RATE if streaming else len(samples) / SAMPLE_RATE
            )
            job.duration_seconds = total_duration

            merged = merge_chunks(
                chunk_segments,
                chunk_starts,
                DEFAULT_OVERLAP_SECONDS,
                total_duration,
            )
            if turns:
                label_segments(merged, turns)
            merged = postprocess_segments(merged, settings)
            job.text = formats.to_txt(merged)
            job.text_normalized = normalize_for_search(job.text)
            session.execute(delete(Segment).where(Segment.job_id == job_id))
            for position, segment in enumerate(merged):
                session.add(
                    Segment(
                        job_id=job_id,
                        position=position,
                        start=segment.start,
                        end=segment.end,
                        text=segment.text,
                        speaker=segment.speaker,
                        confidence=segment.confidence,
                    )
                )

            if job.want_summary:
                try:
                    job.summary = summarizer.summarize(job.text)
                except Exception:
                    # Like diarization, the summary is an enhancement: a
                    # broken LLM endpoint (e.g. an LLM_API_BASE httpx cannot
                    # parse) must not throw away a finished transcript.
                    logger.warning(
                        "summary failed for job %s; completing without one",
                        job_id,
                        exc_info=True,
                    )

            job.status = JobStatus.completed.value
            job.completed_at = utcnow()
            job.progress = 100.0
            record_usage(session, job.user_id, job_id, total_duration)
            if job.callback_url:
                # Built before commit on purpose: attributes are still live,
                # and payload construction can never flip the final status.
                callback = build_payload(job, "job.completed")
            session.commit()
            final_status = JobStatus.completed.value
        except Exception as exc:
            session.rollback()
            job = session.get(Job, job_id)
            message = public_error(exc)
            if job is not None:
                job.status = JobStatus.failed.value
                job.error = message
                if job.callback_url:
                    callback = build_payload(job, "job.failed", error=message)
                session.commit()
            logger.exception("job %s failed", job_id)
            final_status = JobStatus.failed.value

    # Outside the DB session on purpose: network I/O must never hold a
    # transaction open, and a dead endpoint must not fail the job.
    if callback is not None:
        fire_job_callback(callback)
    return final_status
