"""OpenAI-compatible transcription endpoint.

Drop-in replacement for POST /v1/audio/transcriptions: accepts multipart
`file` with optional `language` and `response_format` (json | text | srt | vtt |
verbose_json), authenticates with the same bearer token, runs inline in the
request threadpool and records usage against the monthly quota. For long
recordings prefer POST /jobs, which queues the work instead of blocking.

The text matches what the queued pipeline stores for the same audio: both
paths share ``sokhan.core.postprocess`` (punctuation, then the Persian
orthographic polish). The temporary upload is removed on every exit path.

Two limits protect the service. The decoded duration is charged against the
monthly allowance *before* the transcription runs (and refunded if it
fails), so concurrent requests count against each other; charging only on
success let several requests pass the same check and overrun the allowance.
And at most ``INLINE_MAX_CONCURRENCY`` transcriptions run at once, because
they occupy the request thread pool every other synchronous route shares;
past that the client gets 429 with ``Retry-After`` and should use
``POST /jobs``.

The upload is decoded block by block, never as one array: once to measure
it against the plan, once more while it is transcribed. Memory stays at
one window however long the file is, and a file over the plan's cap is
refused after at most one block past the cap.
"""

import logging
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from faster_whisper.tokenizer import _LANGUAGE_CODES
from sqlalchemy import delete
from sqlalchemy.orm import Session

from sokhan.api.deps import get_current_user
from sokhan.api.limits import (
    ensure_file_cap,
    ensure_monthly_quota,
    ensure_verified_email,
    resolve_plan,
)
from sokhan.api.responses import errors
from sokhan.api.uploads import store_upload
from sokhan.config import get_settings
from sokhan.core.audio import (
    SAMPLE_RATE,
    delete_audio,
    iter_mono_16k_blocks,
    probe_duration_seconds,
)
from sokhan.core.chunking import DEFAULT_OVERLAP_SECONDS, iter_chunks
from sokhan.core.formats import to_srt, to_txt, to_vtt
from sokhan.core.merge import merge_chunks
from sokhan.core.postprocess import postprocess_segments
from sokhan.core.quota import record_usage
from sokhan.core.transcribe import Segment, engine_languages, engine_name, get_transcriber
from sokhan.db import get_db
from sokhan.models import Usage, User

router = APIRouter(prefix="/v1", tags=["openai-compatible"])
logger = logging.getLogger(__name__)

INLINE_BUSY = "too many inline transcriptions are running; retry shortly or use POST /jobs"
_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _inline_slots() -> threading.BoundedSemaphore:
    """The process-wide semaphore, rebuilt when the configured size changes."""
    global _slots
    size = max(1, get_settings().inline_max_concurrency)
    with _slots_lock:
        if _slots is None or _slots[0] != size:
            _slots = (size, threading.BoundedSemaphore(size))
        return _slots[1]


def _decoded_seconds(path: Path, stop_after: float) -> float:
    """Length of the decoded audio, counted block by block.

    Counting stops in the first block past `stop_after`: the request is
    refused at that point anyway.
    """
    samples = 0
    for block in iter_mono_16k_blocks(path):
        samples += block.size
        if samples / SAMPLE_RATE > stop_after:
            break
    return samples / SAMPLE_RATE


def _transcribe(path: Path, duration: float, language: str) -> list[Segment]:
    transcriber = get_transcriber()
    chunk_segments: list[list[Segment]] = []
    chunk_starts: list[float] = []
    chunks = iter_chunks(
        iter_mono_16k_blocks(path), SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS
    )
    for chunk in chunks:
        chunk_segments.append(transcriber.transcribe(chunk.samples, SAMPLE_RATE, language))
        chunk_starts.append(chunk.start)
    merged = merge_chunks(chunk_segments, chunk_starts, DEFAULT_OVERLAP_SECONDS, duration)
    return postprocess_segments(merged, get_settings())


def _refund(session: Session, usage_id: int) -> None:
    """Undo the up-front charge of a run that did not produce a transcript."""
    try:
        session.rollback()
        session.execute(delete(Usage).where(Usage.id == usage_id))
        session.commit()
    except Exception:  # never mask the error that made the run fail
        logger.exception("could not refund usage record %s", usage_id)


_FORMATS = ("json", "text", "srt", "vtt", "verbose_json")
# Whisper's own language codes, plus "auto" for detection (an empty value,
# as some OpenAI clients send, means the same).
_LANGUAGES = frozenset(_LANGUAGE_CODES) | {"auto"}


def _normalize_language(language: str) -> str:
    code = (language or "auto").strip().lower()
    if code not in _LANGUAGES:
        raise HTTPException(
            422, "language must be an ISO-639-1 code Whisper supports (e.g. fa, en) or auto"
        )
    decoded = engine_languages(get_settings())
    if decoded is not None and code not in decoded:
        raise HTTPException(
            422, f"this server's engine transcribes {', '.join(sorted(decoded))}, not {code}"
        )
    return code


@router.post("/audio/transcriptions", responses=errors(401, 402, 403, 413, 429))
def transcribe_audio(
    file: UploadFile = File(...),
    model: str = Form("sokhan"),
    language: str = Form("fa"),
    response_format: str = Form("json"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    if response_format not in _FORMATS:
        raise HTTPException(422, f"response_format must be one of: {', '.join(_FORMATS)}")
    language = _normalize_language(language)

    settings = get_settings()
    ensure_verified_email(user)
    plan = resolve_plan(user)
    # Exhausted allowance: refuse before streaming the body to disk. No row
    # lock, and the transaction ends before the copy and the full decode,
    # which can take seconds; the locked check after decoding decides.
    ensure_monthly_quota(session, user, plan, lock=False)
    session.commit()

    slots = _inline_slots()
    if not slots.acquire(blocking=False):
        raise HTTPException(429, INLINE_BUSY, headers={"Retry-After": "30"})
    try:
        path = store_upload(file, f"inline-{uuid.uuid4()}")
        try:
            # Honest metadata refuses a long file without decoding any of it;
            # the decoded count below decides for files that understate it.
            ensure_file_cap(plan, probe_duration_seconds(path, allow_full_decode=False))
            try:
                duration = _decoded_seconds(path, stop_after=plan.max_file_minutes * 60.0)
            except Exception as exc:
                raise HTTPException(422, "unsupported or corrupted audio file") from exc

            ensure_file_cap(plan, duration)
            ensure_monthly_quota(session, user, plan, incoming_seconds=duration)
            # Charge in the transaction that holds the user-row lock, then
            # release the lock before the long run (refunded if it fails).
            charge = record_usage(session, user.id, None, duration)
            session.commit()
            try:
                merged = _transcribe(path, duration, language)
            except BaseException:
                _refund(session, charge.id)
                raise
        except BaseException:
            session.rollback()
            raise
        finally:
            delete_audio(path)
    finally:
        slots.release()

    used_model = engine_name(settings)
    if settings.engine == "whisper":
        used_model = f"whisper-{used_model}"
    text = to_txt(merged)

    if response_format == "text":
        return Response(text, media_type="text/plain; charset=utf-8")
    if response_format == "srt":
        return Response(
            to_srt(merged, low_confidence_below=settings.low_confidence_threshold),
            media_type="application/x-subrip; charset=utf-8",
        )
    if response_format == "vtt":
        return Response(
            to_vtt(merged, low_confidence_below=settings.low_confidence_threshold),
            media_type="text/vtt; charset=utf-8",
        )

    segments_payload = [
        {
            "id": index,
            "start": segment.start,
            "end": segment.end,
            "text": segment.text,
            "confidence": (
                round(segment.confidence, 3) if segment.confidence is not None else None
            ),
        }
        for index, segment in enumerate(merged)
    ]
    if response_format == "verbose_json":
        return {
            "text": text,
            "model": used_model,
            "language": language,
            "duration": round(duration, 3),
            "segments": segments_payload,
        }
    return {"text": text, "model": used_model}
