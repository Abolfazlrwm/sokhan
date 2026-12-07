"""OpenAI-compatible transcription endpoint.

Drop-in replacement for POST /v1/audio/transcriptions: accepts multipart
`file` with optional `language` and `response_format` (json | text | srt | vtt |
verbose_json), authenticates with the same bearer token, runs inline in the
request threadpool and records usage against the monthly quota. For long
recordings prefer POST /jobs, which queues the work instead of blocking.

The text matches what the queued pipeline stores for the same audio: both
paths share ``sokhan.core.postprocess`` (punctuation, then the Persian
orthographic polish). The temporary upload is removed on every exit path.
"""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from faster_whisper.tokenizer import _LANGUAGE_CODES
from sqlalchemy.orm import Session

from sokhan.api.deps import get_current_user
from sokhan.api.limits import ensure_file_cap, ensure_monthly_quota, resolve_plan
from sokhan.api.uploads import store_upload
from sokhan.config import get_settings
from sokhan.core.audio import SAMPLE_RATE, decode_to_mono_16k, delete_audio
from sokhan.core.chunking import DEFAULT_OVERLAP_SECONDS, chunk_samples
from sokhan.core.formats import to_srt, to_txt, to_vtt
from sokhan.core.merge import merge_chunks
from sokhan.core.postprocess import postprocess_segments
from sokhan.core.quota import record_usage
from sokhan.core.transcribe import get_transcriber
from sokhan.db import get_db
from sokhan.models import User

router = APIRouter(prefix="/v1", tags=["openai-compatible"])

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
    return code


@router.post("/audio/transcriptions")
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
    plan = resolve_plan(user)
    # Exhausted allowance: refuse before streaming the body to disk. No row
    # lock, and the transaction ends before the copy and the full decode,
    # which can take seconds; the locked check after decoding decides.
    ensure_monthly_quota(session, user, plan, lock=False)
    session.commit()

    path = store_upload(file, f"inline-{uuid.uuid4()}")
    try:
        try:
            samples = decode_to_mono_16k(path)
        except Exception as exc:
            raise HTTPException(422, "unsupported or corrupted audio file") from exc

        # The decoded length is authoritative here (no metadata to forge).
        duration = len(samples) / SAMPLE_RATE
        ensure_file_cap(plan, duration)
        ensure_monthly_quota(session, user, plan, incoming_seconds=duration)
        # Release the user-row lock before the long inline transcription.
        session.commit()

        chunks = chunk_samples(samples, SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS)
        transcriber = get_transcriber()
        chunk_segments = [
            transcriber.transcribe(chunk.samples, SAMPLE_RATE, language) for chunk in chunks
        ]
        merged = merge_chunks(
            chunk_segments,
            [chunk.start for chunk in chunks],
            DEFAULT_OVERLAP_SECONDS,
            duration,
        )
        merged = postprocess_segments(merged, settings)
        record_usage(session, user.id, None, duration)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        delete_audio(path)

    used_model = f"whisper-{settings.whisper_model_size}"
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
