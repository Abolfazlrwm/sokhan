"""Upload intake shared by ``POST /jobs`` and ``POST /v1/audio/transcriptions``.

Both routes stream the multipart file to disk (never into memory) under the
``MAX_UPLOAD_MB`` cap and map storage failures to honest status codes.
"""

from pathlib import Path

from fastapi import HTTPException, UploadFile

from sokhan.config import get_settings
from sokhan.core.audio import EmptyUploadError, UploadTooLargeError, save_upload_stream


def store_upload(file: UploadFile, storage_id: str) -> Path:
    """Stream ``file`` to DATA_DIR/audio; 413 past the cap, 422 when empty."""
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    try:
        return save_upload_stream(file.file, storage_id, file.filename or "upload", max_bytes)
    except UploadTooLargeError as exc:
        raise HTTPException(413, "file too large") from exc
    except EmptyUploadError as exc:
        raise HTTPException(422, "empty file") from exc
