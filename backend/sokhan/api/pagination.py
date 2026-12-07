"""Opaque keyset cursors for the job list.

``GET /jobs`` pages newest-first by ``(created_at, id)``; the id breaks ties
between jobs created in the same instant. A cursor encodes the last row of
a page, so the next page starts strictly after it - stable while new jobs
arrive, unlike an offset. Clients treat the value as opaque.
"""

import base64
import binascii
from datetime import datetime

from fastapi import HTTPException

_SEPARATOR = "|"
_MAX_ID_LENGTH = 64


def encode_cursor(created_at: datetime, job_id: str) -> str:
    raw = f"{created_at.isoformat()}{_SEPARATOR}{job_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """``(created_at, id)`` of the row a page ended at; 422 for anything else."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8")
        stamp, separator, job_id = raw.partition(_SEPARATOR)
        if not separator or not job_id or len(job_id) > _MAX_ID_LENGTH:
            raise ValueError("malformed cursor")
        return datetime.fromisoformat(stamp), job_id
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise HTTPException(422, "invalid cursor") from None
