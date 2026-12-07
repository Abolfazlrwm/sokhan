"""Client-supplied file names: what Sokhan stores, shows and sends back.

The multipart ``filename`` is free text chosen by the uploader. It never
reaches the filesystem (``core.audio.upload_path`` names files after the
job id), but it is stored in ``jobs.filename`` (``VARCHAR(255)``), shown by
the dashboard and the bot, used as the DOCX title and becomes the name of
every export download. Before this module it was stored verbatim:

- a name longer than 255 characters failed the INSERT on PostgreSQL with a
  500 after the audio was already on disk;
- path components (``../../x.wav``), control characters and bidi overrides
  were shown as-is, and an ESC (0x1B, which HTTP clients send unescaped)
  made the DOCX export fail with a 500;
- a double quote broke the ``Content-Disposition`` header of downloads.
"""

import re
import unicodedata
from urllib.parse import quote

MAX_FILENAME_CHARS = 255  # jobs.filename is VARCHAR(255)
FALLBACK_FILENAME = "upload"
_MAX_EXTENSION_CHARS = 16

# C0/C1 control characters (tabs and newlines included) become spaces.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Removed outright: unpaired surrogates, the byte-order mark, and the bidi
# embeddings, overrides and isolates that can make a name render as
# something else ("gpj.exe" spoofing). ZWNJ/ZWJ (U+200C/U+200D) and the
# LRM/RLM marks stay: Persian names legitimately contain ZWNJ.
_INVISIBLE_UNSAFE = re.compile(r"[\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]")
# What may appear inside the quoted ASCII ``filename=`` fallback.
_ASCII_UNSAFE = re.compile(r"[^A-Za-z0-9._()+-]+")


def clean_text(value: str) -> str:
    """NFC-normalized text without unsafe characters and whitespace runs.

    Unsafe characters go first: removing one between a letter and a
    combining mark (``e``, U+202A, U+0301) after normalizing left the pair
    decomposed, so the result was not NFC and changed when cleaned again.
    """
    value = unicodedata.normalize("NFC", _INVISIBLE_UNSAFE.sub("", value))
    return " ".join(_CONTROL_CHARS.sub(" ", value).split())


def display_filename(raw: str | None) -> str:
    """A safe display name for an upload, at most 255 characters.

    Keeps only the last path component, removes characters that are unsafe
    to store or show, and shortens long names without losing the
    extension. Empty results fall back to ``"upload"``.
    """
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = clean_text(name)
    if name in ("", ".", ".."):
        return FALLBACK_FILENAME
    if len(name) <= MAX_FILENAME_CHARS:
        return name
    stem, dot, extension = name.rpartition(".")
    if dot and stem and 0 < len(extension) <= _MAX_EXTENSION_CHARS:
        suffix = f".{extension}"
        return stem[: MAX_FILENAME_CHARS - len(suffix)].rstrip() + suffix
    return name[:MAX_FILENAME_CHARS].rstrip()


def content_disposition(filename_base: str, extension: str) -> str:
    """An ``attachment`` header naming a download after its transcript.

    ``filename=`` carries a quoted ASCII-only fallback built from a strict
    character set, so no client input can break the header; ``filename*=``
    carries the real (Persian) name, percent-encoded per RFC 5987/6266.
    """
    name = clean_text(filename_base)
    ascii_base = (
        _ASCII_UNSAFE.sub(
            "_", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        ).strip("._")
    ) or "transcript"
    utf8_name = quote(f"{name or 'transcript'}.{extension}", safe="")
    return f"attachment; filename=\"{ascii_base}.{extension}\"; filename*=UTF-8''{utf8_name}"
