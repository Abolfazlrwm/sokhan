"""Fuzz targets for the code that handles untrusted input.

Each ``check_*`` function takes raw fuzzer bytes, decodes them into the
inputs a client (or the speech engine) could produce, runs the code under
test and asserts its contract. They have no Atheris dependency: ``run.py``
drives them coverage-guided with Atheris/libFuzzer, and
``tests/test_fuzz_targets.py`` replays seeds and pseudo-random inputs on
every platform in the normal test suite.
"""

from __future__ import annotations

import io
import ipaddress
import json
import re
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from xml.etree import ElementTree

from fastapi import HTTPException
from sokhan.api.pagination import decode_cursor, encode_cursor
from sokhan.core.fa_polish import polish_transcript
from sokhan.core.filenames import MAX_FILENAME_CHARS, content_disposition, display_filename
from sokhan.core.formats import to_docx, to_json_transcript, to_srt, to_txt, to_vtt
from sokhan.core.persian import normalize_for_search, normalize_persian
from sokhan.core.punctuation import restore_punctuation
from sokhan.core.webhooks import callback_url_problem, signature_headers, verify_signature

# What a stored or displayed file name must never contain: path separators,
# C0/C1 controls, bidi embeddings/overrides/isolates, BOM, lone surrogates.
_UNSAFE_IN_NAMES = re.compile(
    r"[/\\\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]"
)
_SRT_TIMING = re.compile(r"\d{2,}:\d{2}:\d{2},\d{3} --> \d{2,}:\d{2}:\d{2},\d{3}")
_EXTENSIONS = ("txt", "srt", "vtt", "json", "docx")
_SPEAKERS = (None, "SPEAKER_00", "SPEAKER_01", "گوینده ۱")


class FuzzInput:
    """Turns fuzzer bytes into typed values, deterministically.

    Exhausted input yields zeros and empty strings, so every byte string is
    a valid input and libFuzzer can shrink crashes freely.
    """

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._position = 0

    def take(self, count: int) -> bytes:
        chunk = self._data[self._position : self._position + count]
        self._position += len(chunk)
        return chunk

    def integer(self, upper: int) -> int:
        """An integer in ``[0, upper]``."""
        if upper <= 0:
            return 0
        return int.from_bytes(self.take(4).ljust(4, b"\0"), "little") % (upper + 1)

    def boolean(self) -> bool:
        return bool(self.integer(1))

    def choice(self, options: tuple) -> object:
        return options[self.integer(len(options) - 1)]

    def raw_text(self, max_bytes: int) -> str:
        """Any string a lenient decoder could produce, lone surrogates included."""
        return self.take(self.integer(max_bytes)).decode("utf-8", "surrogateescape")

    def text(self, max_bytes: int) -> str:
        """Valid Unicode text (what the engine or a JSON client sends)."""
        return self.take(self.integer(max_bytes)).decode("utf-8", "replace")

    def rest(self) -> bytes:
        return self.take(len(self._data))


def check_filenames(data: bytes) -> None:
    """Upload names: safe, bounded, NFC, stable; download headers stay valid."""
    source = FuzzInput(data)
    extension = str(source.choice(_EXTENSIONS))
    raw = source.rest().decode("utf-8", "surrogateescape")

    name = display_filename(raw)
    assert 0 < len(name) <= MAX_FILENAME_CHARS, name
    assert not _UNSAFE_IN_NAMES.search(name), ascii(name)
    assert name not in (".", "..")
    assert name == name.strip(), ascii(name)
    assert unicodedata.is_normalized("NFC", name), ascii(name)
    name.encode("utf-8")  # storable in VARCHAR(255) and JSON
    assert display_filename(name) == name, ascii(name)

    header = content_disposition(raw, extension)
    header.encode("ascii")  # a header value never carries raw non-ASCII
    assert "\r" not in header and "\n" not in header
    assert header.startswith('attachment; filename="')
    assert header.count('"') == 2, header


def check_cursor(data: bytes) -> None:
    """``GET /jobs?before=``: 422 for garbage, exact round trip for real cursors."""
    source = FuzzInput(data)
    if source.boolean():
        cursor = source.rest().decode("utf-8", "surrogateescape")
        try:
            stamp, job_id = decode_cursor(cursor)
        except HTTPException as error:
            assert error.status_code == 422
            return
        assert isinstance(stamp, datetime)
        assert 0 < len(job_id) <= 64
        return

    offset_minutes = source.integer(2 * 14 * 60) - 14 * 60
    zone = timezone(timedelta(minutes=offset_minutes)) if source.boolean() else None
    stamp = datetime(
        1 + source.integer(9998),
        1 + source.integer(11),
        1 + source.integer(27),
        source.integer(23),
        source.integer(59),
        source.integer(59),
        source.integer(999_999),
        tzinfo=zone,
    )
    job_id = source.text(64 * 4)[:64] or "x"
    assert decode_cursor(encode_cursor(stamp, job_id)) == (stamp, job_id)


@dataclass
class _Segment:
    start: float
    end: float
    text: str
    speaker: str | None
    confidence: float | None
    original_text: str | None = None


def _segments(source: FuzzInput) -> list[_Segment]:
    segments = []
    for _ in range(source.integer(6)):
        start = source.integer(10_000_000) / 1000
        segments.append(
            _Segment(
                start=start,
                end=start + source.integer(1_000_000) / 1000,
                text=source.text(300),
                speaker=source.choice(_SPEAKERS),  # type: ignore[arg-type]
                confidence=source.integer(1000) / 1000 if source.boolean() else None,
                original_text=source.text(40) if source.boolean() else None,
            )
        )
    return segments


def check_exports(data: bytes) -> None:
    """SRT, WebVTT, TXT and JSON stay well-formed whatever the recognized text is."""
    source = FuzzInput(data)
    segments = _segments(source)
    title = source.text(300)

    srt = to_srt(segments, low_confidence_below=0.5)
    if segments:
        blocks = srt.rstrip("\n").split("\n\n")
        assert len(blocks) == len(segments), srt
        for position, block in enumerate(blocks, start=1):
            lines = block.split("\n")
            assert len(lines) == 3, block
            assert lines[0] == str(position)
            assert _SRT_TIMING.fullmatch(lines[1]), lines[1]
    else:
        assert srt == ""

    vtt = to_vtt(segments, low_confidence_below=0.5)
    assert vtt.startswith("WEBVTT\n")
    assert vtt.count(" --> ") == len(segments), vtt

    assert isinstance(to_txt(segments), str)
    document = json.loads(to_json_transcript(segments, filename=title, language="fa"))
    assert len(document["segments"]) == len(segments)


def check_docx(data: bytes) -> None:
    """The Word export is a valid package with XML 1.0 parts for any text."""
    source = FuzzInput(data)
    segments = _segments(source)
    title = source.text(300)
    docx = to_docx(segments, title=title, low_confidence_below=0.5)
    with zipfile.ZipFile(io.BytesIO(docx)) as archive:
        ElementTree.fromstring(archive.read("word/document.xml"))


def check_text(data: bytes) -> None:
    """Persian post-processing never fails, and search keys are stable."""
    text = data.decode("utf-8", "replace")
    assert isinstance(restore_punctuation(text), str)
    assert isinstance(polish_transcript(text), str)
    assert isinstance(normalize_persian(text), str)
    key = normalize_for_search(text)
    assert normalize_for_search(key) == key, ascii(text)


def check_webhooks(data: bytes) -> None:
    """Signatures verify exactly; hostile headers and callback URLs never raise."""
    source = FuzzInput(data)
    secret = source.text(64) or "s"
    stamp = source.integer(4_000_000_000)
    body = source.take(source.integer(512))
    headers = signature_headers(secret, body, timestamp=stamp)
    signature = headers["X-Sokhan-Signature"]
    timestamp = headers["X-Sokhan-Timestamp"]
    assert verify_signature(secret, body, signature, timestamp, now=stamp)
    assert not verify_signature(secret, body + b"x", signature, timestamp, now=stamp)
    assert not verify_signature(secret + "x", body, signature, timestamp, now=stamp)

    hostile_signature = source.raw_text(200)
    hostile_timestamp = source.raw_text(40)
    result = verify_signature(secret, body, hostile_signature, hostile_timestamp, now=stamp)
    assert isinstance(result, bool)

    url = source.rest().decode("utf-8", "surrogateescape")
    problem = callback_url_problem(url, allow_private=False)
    assert problem is None or isinstance(problem, str)
    if problem is None:
        parts = urlsplit(url)
        assert parts.scheme.lower() in ("http", "https") and parts.hostname
        try:
            address = ipaddress.ip_address(parts.hostname.split("%", 1)[0])
        except ValueError:
            return  # a DNS name: resolved and re-checked at delivery time
        assert address.is_global, url  # a literal private address is refused


TARGETS: dict[str, Callable[[bytes], None]] = {
    "filenames": check_filenames,
    "cursor": check_cursor,
    "exports": check_exports,
    "docx": check_docx,
    "text": check_text,
    "webhooks": check_webhooks,
}
