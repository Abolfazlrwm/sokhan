"""Job lifecycle: upload, status, transcripts, summary and delete."""

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from sokhan.api.deps import get_current_user
from sokhan.api.limits import (
    ensure_file_cap,
    ensure_monthly_quota,
    ensure_verified_email,
    resolve_plan,
)
from sokhan.api.pagination import decode_cursor, encode_cursor
from sokhan.api.responses import errors
from sokhan.api.serializers import job_to_detail, job_to_out
from sokhan.api.uploads import store_upload
from sokhan.config import get_settings
from sokhan.core.audio import delete_audio, probe_duration_seconds
from sokhan.core.filenames import content_disposition, display_filename
from sokhan.core.formats import to_docx, to_json_transcript, to_srt, to_txt, to_vtt
from sokhan.core.persian import normalize_for_search
from sokhan.core.webhooks import callback_url_problem
from sokhan.db import get_db
from sokhan.models import Job, JobStatus, Segment, User, job_list_options, utcnow
from sokhan.schemas import JobCreated, JobDetailOut, JobListResponse, SegmentCorrection
from sokhan.worker.tasks import enqueue_job

router = APIRouter(prefix="/jobs", tags=["jobs"])
logger = logging.getLogger(__name__)

_ALLOWED_LANGUAGES = ("fa", "en", "auto")
QUEUE_UNAVAILABLE = "the transcription queue is unavailable, try again shortly"


def _queue_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, QUEUE_UNAVAILABLE, headers={"Retry-After": "30"}
    )


def _get_owned_job(session: Session, job_id: str, user: User) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return job


@router.post(
    "",
    response_model=JobCreated,
    status_code=status.HTTP_201_CREATED,
    responses=errors(401, 402, 403, 413, 503),
)
def create_job(
    file: UploadFile = File(...),
    language: str = Form("fa"),
    want_summary: bool = Form(False),
    callback_url: str | None = Form(None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobCreated:
    if language not in _ALLOWED_LANGUAGES:
        language = "fa"

    if callback_url is not None:
        callback_url = callback_url.strip() or None
    settings = get_settings()
    if callback_url:
        if len(callback_url) > 2048:
            raise HTTPException(
                422,
                "callback_url must be an http(s) URL of at most 2048 characters",
            )
        problem = callback_url_problem(callback_url, settings.webhook_allow_private_targets)
        if problem:
            raise HTTPException(422, problem)
    ensure_verified_email(user)
    plan = resolve_plan(user)
    # Cheap gate before any byte is stored: an exhausted allowance is a 402
    # without streaming a 200 MB body to disk first. It takes no row lock,
    # and the transaction ends here: copying and probing the file must not
    # hold the account lock or a pooled connection (the locked check below
    # is the authoritative one).
    ensure_monthly_quota(session, user, plan, lock=False)
    session.commit()

    job_id = str(uuid.uuid4())
    # Streamed to disk block by block under MAX_UPLOAD_MB (audit SEC-01).
    path = store_upload(file, job_id)
    try:
        duration = probe_duration_seconds(path)
    except Exception as exc:
        delete_audio(path)
        raise HTTPException(
            422,
            "unsupported or corrupted audio file",
        ) from exc

    # Per-file cap, then the file itself must fit in what is left of the
    # month after completed usage and pending reservations (audit SEC-02).
    # The probed duration comes from container metadata the uploader
    # controls; the worker re-checks the decoded length (audit SEC-03).
    # The stored file must not leak on rejection.
    try:
        ensure_file_cap(plan, duration)
        ensure_monthly_quota(session, user, plan, incoming_seconds=duration or 0.0)
    except HTTPException:
        session.rollback()
        delete_audio(path)
        raise

    queued_at = utcnow()
    job = Job(
        id=job_id,
        user_id=user.id,
        filename=display_filename(file.filename),
        stored_path=str(path),
        language=language,
        want_summary=want_summary,
        callback_url=callback_url,
        duration_seconds=duration,
        status=JobStatus.queued.value,
        queued_at=queued_at,
        published_at=queued_at,
    )
    session.add(job)
    session.commit()
    try:
        enqueue_job(job_id)
    except Exception:
        # Broker unreachable. Left alone, the row would stay queued until a
        # worker restarts while its duration counts against the monthly
        # allowance, so the upload is undone - unless a worker already
        # claimed it, which proves the message did reach the queue.
        logger.exception("could not enqueue job %s", job_id)
        removed = (
            session.connection()
            .execute(delete(Job).where(Job.id == job_id, Job.status == JobStatus.queued.value))
            .rowcount
        )
        session.commit()
        if removed:
            delete_audio(path)
            raise _queue_unavailable() from None
    return JobCreated(id=job_id, status=JobStatus.queued.value)


@router.get("", response_model=JobListResponse, responses=errors(401))
def list_jobs(
    limit: int = Query(100, ge=1, le=200),
    before: str | None = Query(
        None, max_length=256, description="`next_cursor` of the previous page"
    ),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobListResponse:
    """The caller's jobs, newest first, one page at a time."""
    stmt = select(Job).options(*job_list_options()).where(Job.user_id == user.id)
    if before is not None:
        created_at, job_id = decode_cursor(before)
        stmt = stmt.where(
            or_(
                Job.created_at < created_at,
                and_(Job.created_at == created_at, Job.id < job_id),
            )
        )
    # One row beyond the page tells whether another page exists.
    rows = session.scalars(
        stmt.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1].created_at, page[-1].id) if len(rows) > limit else None
    total = session.scalar(select(func.count()).select_from(Job).where(Job.user_id == user.id))
    return JobListResponse(
        items=[job_to_out(job) for job in page], total=int(total or 0), next_cursor=next_cursor
    )


@router.get("/{job_id}", response_model=JobDetailOut, responses=errors(401, 404))
def get_job(
    job_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobDetailOut:
    return job_to_detail(_get_owned_job(session, job_id, user))


@router.patch(
    "/{job_id}/segments/{position}",
    response_model=JobDetailOut,
    responses=errors(401, 403, 404, 409),
)
def correct_segment(
    job_id: str,
    position: int,
    correction: SegmentCorrection,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobDetailOut:
    """Correct one 1-based cue, or restore it by submitting an explicit null text."""
    # Claim the version before reading segments. Competing writes on the same
    # job cannot both rebuild its transcript from different snapshots (SQLite
    # and Postgres). Scope the write by owner, state AND expected revision.
    claim = session.connection().execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.user_id == user.id,
            Job.status == JobStatus.completed.value,
            Job.transcript_revision == correction.expected_revision,
        )
        .values(transcript_revision=Job.transcript_revision + 1)
    )
    job = _get_owned_job(session, job_id, user)
    if not claim.rowcount:
        if job.status != JobStatus.completed.value:
            raise HTTPException(409, "only completed transcripts can be corrected")
        raise HTTPException(409, detail={"code": "stale_transcript"})
    segments = job.segments
    segment = next((s for s in segments if s.position + 1 == position), None)
    if segment is None:
        raise HTTPException(404, "segment not found")
    original = segment.original_text if segment.original_text is not None else segment.text
    replacement = original if correction.text is None else correction.text
    if replacement == segment.text:
        session.rollback()  # undo the claim; a no-op is not a new revision
        return job_to_detail(job)

    segment.original_text = None if replacement == original else original
    segment.text = replacement
    job.text = to_txt(segments)
    job.text_normalized = normalize_for_search(job.text)
    if any(s.original_text is not None for s in segments):
        if job.summary is not None:
            job.original_summary, job.summary = job.summary, None
    elif job.original_summary is not None:
        job.summary, job.original_summary = job.original_summary, None
    response = job_to_detail(job)
    session.commit()
    return response


@router.get("/{job_id}/summary", responses=errors(401, 404, 409))
def get_job_summary(
    job_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    job = _get_owned_job(session, job_id, user)
    if job.original_summary is not None:
        raise HTTPException(409, detail={"code": "summary_outdated"})
    if job.summary is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no summary available")
    return {"summary": job.summary}


@router.get("/{job_id}/transcript", responses=errors(401, 404, 409))
def get_job_transcript(
    job_id: str,
    format: str = "txt",
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    job = _get_owned_job(session, job_id, user)
    if job.status != JobStatus.completed.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "job is not completed yet")

    segments = session.scalars(
        select(Segment).where(Segment.job_id == job_id).order_by(Segment.position)
    ).all()
    filename_base = job.filename.rsplit(".", 1)[0] or job.id
    review_threshold: float | None = get_settings().low_confidence_threshold

    if format == "txt":
        return Response(
            to_txt(list(segments)),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": content_disposition(filename_base, "txt")},
        )
    if format == "srt":
        return Response(
            to_srt(list(segments), low_confidence_below=review_threshold),
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": content_disposition(filename_base, "srt")},
        )
    if format == "vtt":
        return Response(
            to_vtt(list(segments), low_confidence_below=review_threshold),
            media_type="text/vtt; charset=utf-8",
            headers={"Content-Disposition": content_disposition(filename_base, "vtt")},
        )
    if format == "json":
        return Response(
            to_json_transcript(
                list(segments),
                filename=job.filename,
                language=job.language,
                duration_seconds=job.duration_seconds,
            ),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": content_disposition(filename_base, "json")},
        )
    if format == "docx":
        document = to_docx(
            list(segments),
            title=job.filename.rsplit(".", 1)[0] or "Transcript",
            low_confidence_below=review_threshold,
        )
        return Response(
            document,
            media_type=("application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            headers={"Content-Disposition": content_disposition(filename_base, "docx")},
        )
    raise HTTPException(
        422,
        "format must be txt, srt, vtt, json or docx",
    )


@router.post(
    "/{job_id}/retry",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
    responses=errors(401, 402, 403, 404, 409, 410, 503),
)
def retry_job(
    job_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JobCreated:
    """Queue a failed job again on its stored audio (no re-upload needed).

    The retry passes the same plan gates as a new upload — the file cap and
    the monthly allowance with its reservations — since it consumes the
    same transcription minutes.
    """
    job = _get_owned_job(session, job_id, user)
    if job.status != JobStatus.failed.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "only failed jobs can be retried")
    if job.audio_deleted_at is not None or not Path(job.stored_path).is_file():
        raise HTTPException(
            status.HTTP_410_GONE, "the audio of this job is no longer stored; upload it again"
        )
    ensure_verified_email(user)
    plan = resolve_plan(user)
    ensure_file_cap(plan, job.duration_seconds)
    ensure_monthly_quota(session, user, plan, incoming_seconds=job.duration_seconds or 0.0)
    previous_error = job.error
    job.status = JobStatus.queued.value
    job.error = None
    job.progress = 0.0
    job.attempts = 0
    job.heartbeat_at = None
    job.completed_at = None
    job.queued_at = job.published_at = utcnow()
    session.commit()
    try:
        enqueue_job(job.id)
    except Exception:
        # Same reasoning as in create_job: a queued row nobody will pick up
        # would hold the quota; put the job back to failed, keep its audio.
        logger.exception("could not enqueue retry of job %s", job.id)
        reverted = (
            session.connection()
            .execute(
                update(Job)
                .where(Job.id == job.id, Job.status == JobStatus.queued.value)
                .values(status=JobStatus.failed.value, error=previous_error)
            )
            .rowcount
        )
        session.commit()
        if reverted:
            raise _queue_unavailable() from None
    return JobCreated(id=job.id, status=JobStatus.queued.value)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT, responses=errors(401, 403, 404))
def delete_job(
    job_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> None:
    job = _get_owned_job(session, job_id, user)
    delete_audio(job.stored_path)
    session.delete(job)
    session.commit()
