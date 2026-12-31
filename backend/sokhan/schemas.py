"""Pydantic request and response schemas for the REST API."""

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from sokhan.models import as_aware


def _well_formed_text(value: str) -> str:
    """Reject strings that are not valid Unicode text.

    A JSON body may spell an unpaired surrogate (``"\\ud800"``). Python
    decodes it into a ``str`` that cannot be encoded as UTF-8, so hashing a
    password or token, or storing the value, failed later with a 500.
    Refusing it at the boundary turns that into an ordinary 422.
    """
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("text must be valid Unicode (unpaired surrogate found)") from None
    return value


# Every free-text field of a JSON request body uses this type.
WellFormedText = Annotated[str, AfterValidator(_well_formed_text)]

# Every timestamp in a response uses this type: aware UTC, so it serializes
# with its offset ("...Z") on SQLite as well as PostgreSQL. A browser reads
# an ISO string without an offset as local time.
UtcDateTime = Annotated[datetime, AfterValidator(as_aware)]


class AuthResponse(BaseModel):
    id: str
    email: str
    api_token: str
    # Sent back as X-CSRF-Token on cookie-authenticated writes; absent for
    # flows that set no cookie (the Telegram bot).
    csrf_token: str | None = None


class SessionOut(BaseModel):
    id: str
    email: str
    csrf_token: str
    # Whether the owner confirmed the address; null for Telegram accounts,
    # which have none.
    email_verified: bool | None = None


class SessionStatus(BaseModel):
    """GET /auth/status: who is signed in, if anyone (never a 401)."""

    signed_in: bool
    id: str | None = None
    email: str | None = None
    csrf_token: str | None = None
    email_verified: bool | None = None
    # Whether this server sends email (password reset, verification): the
    # dashboard shows those flows only when it does.
    email_enabled: bool = False
    # Whether uploads need a confirmed address (REQUIRE_VERIFIED_EMAIL).
    email_verification_required: bool = False


class Accepted(BaseModel):
    """A request was accepted; any email it causes is sent in the background."""

    status: str = "accepted"


class EmailVerified(BaseModel):
    email: str
    email_verified: bool


class JobCreated(BaseModel):
    id: str
    status: str


class JobOut(BaseModel):
    id: str
    filename: str
    status: str
    progress: float
    duration_seconds: float
    created_at: UtcDateTime
    has_summary: bool


class SegmentOut(BaseModel):
    """One transcript span with absolute timestamps (seconds).

    `position` is a 1-based ordinal matching the SRT block numbering.
    `confidence` in (0, 1] is the mean probability the model gave the
    segment's words (transcripts from before 1.14, or with
    WHISPER_WORD_CONFIDENCE off: exp(avg_logprob) of its 30-second window),
    or null when the engine does not produce one or the text is human-edited.
    """

    position: int
    start: float
    end: float
    speaker: str | None = None
    confidence: float | None = None
    text: str
    original_text: str | None = None


class SegmentCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(strict=True, ge=0, le=2_147_483_646)
    # Explicit null restores the originally stored ASR text.
    text: str | None = Field(max_length=5000)

    @field_validator("text")
    @classmethod
    def single_line(cls, value: str | None) -> str | None:
        if value is None:
            return None
        # A subtitle cue is one logical line. Preserve letters, numbers and
        # ZWNJ, but reject characters that cannot safely be stored in XML/DOCX.
        for char in value:
            n = ord(char)
            if (
                (n < 32 and char not in "\t\n\r")
                or 0x7F <= n <= 0x9F
                or 0xD800 <= n <= 0xDFFF
                or n in (0xFFFE, 0xFFFF)
            ):
                raise ValueError("invalid control character in transcript")
        result = " ".join(value.split())
        if not result:
            raise ValueError("transcript text must not be blank")
        return result


class JobDetailOut(JobOut):
    transcript_revision: int = 0
    review_threshold: float = 0.9
    summary_outdated: bool = False
    language: str
    want_summary: bool
    # Echoed so callers can verify which endpoint will be called back; the
    # signing secret never leaves the server (see WEBHOOK_SIGNING_SECRET).
    callback_url: str | None = None
    completed_at: UtcDateTime | None = None
    error: str | None = None
    summary: str | None = None
    text: str | None = None
    segments: list[SegmentOut] = []
    # False once the retention policy removed the recording (retry is then
    # impossible; the transcript stays).
    audio_available: bool = True
    audio_deleted_at: UtcDateTime | None = None


class JobListResponse(BaseModel):
    items: list[JobOut]
    total: int
    next_cursor: str | None = Field(
        default=None,
        description="Pass as `before` to fetch the next (older) page; null on the last page.",
    )


class QuotaResponse(BaseModel):
    plan: str
    plan_expires_at: UtcDateTime | None = None
    max_file_minutes: int
    limit_minutes: int
    used_minutes: float
    # Minutes held by queued/processing jobs (excluded from remaining).
    reserved_minutes: float = 0.0
    remaining_minutes: float
    month: str
    # Whether this server can summarize at all (SUMMARY_ENABLED and an LLM
    # endpoint); clients offer the summary option only when it is true.
    summary_available: bool = False


class PlanOut(BaseModel):
    """One entry of the public plan catalogue (GET /plans)."""

    code: str
    title_fa: str
    title_en: str
    max_file_minutes: int
    monthly_minutes: int


class PlanListResponse(BaseModel):
    plans: list[PlanOut]


class PlanGrantRequest(BaseModel):
    plan: WellFormedText  # "free" or "pro"
    days: int = 30


class PlanAssignmentOut(BaseModel):
    email: str
    plan: str
    plan_expires_at: UtcDateTime | None = None


class HealthResponse(BaseModel):
    status: str
    version: str
    # The engine in use: a Whisper model, or tinyasr:<pack> (the name predates ENGINE).
    whisper_model: str
    celery_enabled: bool
