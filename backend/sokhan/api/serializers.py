"""Serialization helpers shared by the jobs and search routers."""

from sokhan.config import get_settings
from sokhan.models import Job, Segment
from sokhan.schemas import JobDetailOut, JobOut, SegmentOut


def job_to_out(job: Job) -> JobOut:
    return JobOut(
        id=job.id,
        filename=job.filename,
        status=job.status,
        progress=job.progress,
        duration_seconds=job.duration_seconds,
        created_at=job.created_at,
        has_summary=job.summary is not None,
    )


def segment_to_out(segment: Segment) -> SegmentOut:
    return SegmentOut(
        position=segment.position + 1,  # expose 1-based, like SRT numbering
        start=segment.start,
        end=segment.end,
        speaker=segment.speaker,
        confidence=None if segment.original_text is not None else segment.confidence,
        text=segment.text,
        original_text=segment.original_text,
    )


def job_to_detail(job: Job) -> JobDetailOut:
    return JobDetailOut(
        transcript_revision=job.transcript_revision,
        review_threshold=get_settings().low_confidence_threshold,
        summary_outdated=job.original_summary is not None,
        id=job.id,
        filename=job.filename,
        status=job.status,
        progress=job.progress,
        duration_seconds=job.duration_seconds,
        created_at=job.created_at,
        has_summary=job.summary is not None,
        language=job.language,
        want_summary=job.want_summary,
        callback_url=job.callback_url,
        completed_at=job.completed_at,
        error=job.error,
        summary=job.summary,
        text=job.text,
        audio_available=job.audio_deleted_at is None,
        audio_deleted_at=job.audio_deleted_at,
        segments=[segment_to_out(segment) for segment in job.segments],
    )
