"""Self-service account data: export everything, or delete everything.

- ``GET /account/export`` returns one JSON document with the account, every
  job (transcript, summary, segments) and the usage history. Secrets
  (password hash, token hash) are never included.
- ``DELETE /account`` removes the account, its jobs, segments, usage records
  and every stored recording, then clears the session cookies. Web accounts
  confirm with their email and must re-enter their password; Telegram
  accounts (no password, synthetic email) confirm with the word ``DELETE``.
"""

import json
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from sokhan import __version__
from sokhan.api.deps import SESSION_COOKIE, get_current_user
from sokhan.api.responses import errors
from sokhan.api.routes_auth import check_account_password
from sokhan.core.audio import delete_audio
from sokhan.db import get_db
from sokhan.models import Job, Segment, Usage, User, utcnow
from sokhan.schemas import WellFormedText

router = APIRouter(prefix="/account", tags=["account"])


def _iso(moment):
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


@router.get("/export", responses=errors(401))
def export_account(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    # One extra query for every segment of every job, instead of one
    # lazy load per job (an archive of 500 jobs used to cost 501 queries).
    jobs = session.scalars(
        select(Job)
        .options(selectinload(Job.segments))
        .where(Job.user_id == user.id)
        .order_by(Job.created_at)
    ).all()
    usage = session.scalars(
        select(Usage).where(Usage.user_id == user.id).order_by(Usage.created_at)
    ).all()
    document = {
        "format": "sokhan-export/1",
        "exported_at": _iso(utcnow()),
        "sokhan_version": __version__,
        "account": {
            "id": user.id,
            "email": user.email,
            "telegram_id": user.telegram_id,
            "plan": user.plan,
            "plan_expires_at": _iso(user.plan_expires_at),
            "created_at": _iso(user.created_at),
        },
        "jobs": [
            {
                "id": job.id,
                "filename": job.filename,
                "language": job.language,
                "status": job.status,
                "duration_seconds": job.duration_seconds,
                "created_at": _iso(job.created_at),
                "completed_at": _iso(job.completed_at),
                "audio_deleted_at": _iso(job.audio_deleted_at),
                "error": job.error,
                "text": job.text,
                "summary": job.summary,
                "original_summary": job.original_summary,
                "transcript_revision": job.transcript_revision,
                "segments": [
                    {
                        "start": segment.start,
                        "end": segment.end,
                        "speaker": segment.speaker,
                        "confidence": None
                        if segment.original_text is not None
                        else segment.confidence,
                        "model_confidence": segment.confidence,
                        "text": segment.text,
                        "original_text": segment.original_text,
                    }
                    for segment in job.segments
                ],
            }
            for job in jobs
        ],
        "usage": [
            {"job_id": row.job_id, "seconds": row.seconds, "created_at": _iso(row.created_at)}
            for row in usage
        ],
    }
    stamp = utcnow().strftime("%Y%m%d")
    return Response(
        json.dumps(document, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="sokhan-export-{stamp}.json"'},
    )


TELEGRAM_CONFIRMATION = "DELETE"


class DeleteAccount(BaseModel):
    # The account email (web accounts) or "DELETE" (Telegram accounts).
    confirm: WellFormedText
    password: WellFormedText | None = None


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, responses=errors(401, 403, 429))
def delete_account(
    payload: DeleteAccount,
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    if user.telegram_id is not None:
        if payload.confirm.strip() != TELEGRAM_CONFIRMATION:
            raise HTTPException(422, f'type "{TELEGRAM_CONFIRMATION}" to confirm')
    else:
        if payload.confirm.strip().lower() != user.email.lower():
            raise HTTPException(422, "type the account email to confirm")
        # Throttled like the password change: a stolen session must not
        # become an unlimited password-guessing oracle.
        check_account_password(user, payload.password)

    jobs = session.scalars(select(Job).where(Job.user_id == user.id)).all()
    for job in jobs:
        delete_audio(job.stored_path)
    job_ids = [job.id for job in jobs]
    if job_ids:
        session.execute(delete(Segment).where(Segment.job_id.in_(job_ids)))
        session.execute(delete(Job).where(Job.id.in_(job_ids)))
    session.execute(delete(Usage).where(Usage.user_id == user.id))
    session.execute(delete(User).where(User.id == user.id))
    session.commit()

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    for cookie in (SESSION_COOKIE, "sokhan_device"):
        response.delete_cookie(cookie, path="/")
    return response
