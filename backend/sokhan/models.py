"""Database models: users, transcription jobs, segments and usage records.

All timestamps are stored timezone-aware in UTC.
"""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, defer, mapped_column, relationship
from sqlalchemy.orm.interfaces import LoaderOption

from sokhan.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_aware(moment: datetime | None) -> datetime | None:
    """A stored timestamp as an aware UTC value.

    PostgreSQL returns aware values; SQLite drops the zone and hands back
    naive UTC. Serialized without an offset, a browser reads such a value as
    *local* time, so every timestamp passes through here before it leaves
    the API.
    """
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


def new_id() -> str:
    return str(uuid.uuid4())


class JobStatus(str, enum.Enum):
    queued = "queued"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # SHA-256 of the active API token; the raw token is only shown once.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # Subscription tier ("free" or "pro"). A "pro" value only grants the
    # pro limits while plan_expires_at is in the future — see core/plans.py.
    plan: Mapped[str] = mapped_column(String(16), default="free", nullable=False)
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # When the owner proved they read mail at ``email`` (verification or
    # password-reset link); null = never. Telegram accounts stay null.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    jobs: Mapped[list["Job"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(1024))
    language: Mapped[str] = mapped_column(String(16), default="fa")
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.queued.value, index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    want_summary: Mapped[bool] = mapped_column(Boolean, default=False)
    # Optional HTTP(S) endpoint the worker POSTs a signed completion event
    # to (see sokhan.core.webhooks); null = no callback for this job.
    callback_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_normalized: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Hide a machine summary while human corrections exist; do not destroy it.
    original_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Liveness of the worker that owns a processing job: refreshed with every
    # progress write. A stale heartbeat lets another delivery take over.
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Pipeline runs started for this job; capped by JOB_MAX_ATTEMPTS so a
    # file that kills the worker (OOM) cannot crash-loop it forever.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # When the job (re-)entered the queue: set on upload and on retry. The
    # queue-age metric reads it; created_at would make a retried old job
    # look like a queue stuck for days. Null on rows older than 0009.
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Last hand-off to the broker. The orphan sweep republishes a job only
    # when this is older than JOB_STALE_SECONDS, by compare-and-set, so a
    # long legitimate backlog is not republished every sweep period.
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set when the stored audio was removed by the retention policy; the
    # transcript and segments stay.
    audio_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="jobs")
    segments: Mapped[list["Segment"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="Segment.position"
    )


def job_list_options() -> list[LoaderOption]:
    """Loader options for job *lists* (dashboard list, search results).

    A list row shows id, name, status, progress, duration, date and whether
    a summary exists. The transcript columns can be hundreds of kilobytes
    per job and the dashboard re-reads the list every 3 s while a job runs,
    so they stay in the database. ``raiseload`` makes any later access an
    error instead of a silent per-row lazy load.
    """
    return [
        defer(column, raiseload=True)
        for column in (Job.text, Job.text_normalized, Job.original_summary)
    ]


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), index=True)
    position: Mapped[int] = mapped_column(default=0)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)
    # Set once on the first human correction, cleared when that correction is undone.
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    speaker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # In (0, 1] from the engine: the mean probability of the segment's words
    # (since 1.14; before, and with WHISPER_WORD_CONFIDENCE off, the
    # exp(avg_logprob) of its 30-second window). Null for rows written before
    # the confidence pass existed or by engines that produce none.
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    job: Mapped[Job] = relationship(back_populates="segments")


class Usage(Base):
    """Audit record of consumed transcription seconds; drives monthly quotas."""

    __tablename__ = "usage_records"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    seconds: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
