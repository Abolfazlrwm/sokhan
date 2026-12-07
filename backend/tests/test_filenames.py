"""Upload display names and download headers (sokhan.core.filenames)."""

import re
from urllib.parse import unquote

import pytest
from sokhan.core.filenames import (
    FALLBACK_FILENAME,
    MAX_FILENAME_CHARS,
    content_disposition,
    display_filename,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../secret/folder/voice.wav", "voice.wav"),
        ("C:\\Users\\me\\Desktop\\\u062c\u0644\u0633\u0647.mp3", "\u062c\u0644\u0633\u0647.mp3"),
        ("meeting\x1bnotes.wav", "meeting notes.wav"),
        ("line\r\nbreak\t.ogg", "line break .ogg"),
        ("invoice\u202egpj.exe", "invoicegpj.exe"),  # right-to-left override removed
        ("\ufeffbom.wav", "bom.wav"),
        ("a\ud800b.wav", "ab.wav"),
        ("e\u0301te.ogg", "\u00e9te.ogg"),  # NFC
        ("  spaced   out  .m4a ", "spaced out .m4a"),
        (None, FALLBACK_FILENAME),
        ("", FALLBACK_FILENAME),
        ("   ", FALLBACK_FILENAME),
        ("..", FALLBACK_FILENAME),
        ("dir/", FALLBACK_FILENAME),
    ],
)
def test_display_filename_is_a_clean_basename(raw, expected):
    assert display_filename(raw) == expected


def test_display_filename_keeps_persian_zwnj():
    name = "\u06af\u0632\u0627\u0631\u0634\u200c\u0647\u0627.m4a"
    assert display_filename(name) == name


def test_long_names_fit_the_column_and_keep_their_extension():
    persian = display_filename("\u062c" * 400 + ".mp3")
    assert len(persian) == MAX_FILENAME_CHARS
    assert persian.endswith(".mp3")
    no_extension = display_filename("x" * 1000)
    assert len(no_extension) == MAX_FILENAME_CHARS


_HEADER = re.compile(
    r'^attachment; filename="(?P<fallback>[^"\\]*)"; '
    r"filename\*=UTF-8''(?P<encoded>[A-Za-z0-9%._~-]+)$"
)


def _parse(header: str) -> tuple[str, str]:
    """(ASCII fallback, decoded UTF-8 name) of a well-formed header."""
    match = _HEADER.match(header)
    assert match, header
    return match["fallback"], unquote(match["encoded"])


@pytest.mark.parametrize(
    "base",
    [
        'my "best" talk',
        "a\r\nSet-Cookie: x=1",
        "back\\slash; name=evil",
        "\u06af\u0632\u0627\u0631\u0634 \u062c\u0644\u0633\u0647",
        "",
    ],
)
def test_content_disposition_is_always_well_formed(base):
    header = content_disposition(base, "srt")
    assert header.isascii()
    assert "\r" not in header and "\n" not in header
    fallback, name = _parse(header)
    assert fallback.endswith(".srt")
    assert all(char.isascii() and (char.isalnum() or char in "._()+-") for char in fallback)
    assert name.endswith(".srt")
    assert "\r" not in name and "\n" not in name


def test_content_disposition_carries_the_persian_name():
    persian = "\u06af\u0632\u0627\u0631\u0634 \u062c\u0644\u0633\u0647"
    assert _parse(content_disposition(persian, "txt")) == ("transcript.txt", f"{persian}.txt")
    assert _parse(content_disposition('my "best" talk', "txt")) == (
        "my_best_talk.txt",
        'my "best" talk.txt',
    )


def test_upload_stores_a_clean_name_and_exports_stay_valid(
    client, auth, wav_bytes, fake_engine, wait_for_job
):
    raw_name = (
        "../uploads/\u062c\u0644\u0633\u0647\x1b\u0647\u0641\u062a\u0647" + "\u0627" * 300 + ".wav"
    )
    created = client.post("/jobs", headers=auth, files={"file": (raw_name, wav_bytes, "audio/wav")})
    assert created.status_code == 201
    detail = wait_for_job(client, auth, created.json()["id"])
    assert detail["status"] == "completed"
    assert len(detail["filename"]) == MAX_FILENAME_CHARS
    assert detail["filename"].startswith("\u062c\u0644\u0633\u0647 \u0647\u0641\u062a\u0647")
    assert detail["filename"].endswith(".wav")
    for export in ("txt", "srt", "vtt", "json", "docx"):
        response = client.get(f"/jobs/{detail['id']}/transcript?format={export}", headers=auth)
        assert response.status_code == 200, export
        _, name = _parse(response.headers["content-disposition"])
        assert name.endswith(f".{export}")


def test_a_quoted_multipart_filename_cannot_break_the_download_header(
    client, auth, wav_bytes, fake_engine, wait_for_job
):
    # Raw body: HTTP clients percent-encode quotes, but the multipart
    # grammar allows a backslash-escaped one.
    boundary = "sokhanboundary"
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="my \\"best\\" talk.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode()
        + wav_bytes
        + f"\r\n--{boundary}--\r\n".encode()
    )
    created = client.post(
        "/jobs",
        headers={**auth, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        content=body,
    )
    assert created.status_code == 201
    detail = wait_for_job(client, auth, created.json()["id"])
    assert detail["filename"] == 'my "best" talk.wav'
    response = client.get(f"/jobs/{detail['id']}/transcript?format=txt", headers=auth)
    assert _parse(response.headers["content-disposition"]) == (
        "my_best_talk.txt",
        'my "best" talk.txt',
    )


def test_names_are_nfc_after_unsafe_characters_are_removed():
    """Found by fuzzing: a bidi override between a letter and its combining
    mark was removed after NFC normalization, so the stored name was not NFC
    and changed when cleaned again."""
    import unicodedata

    for raw in ("e\u202a\u0301.wav", "uL\udccc\u0331|.mp3"):
        name = display_filename(raw)
        assert unicodedata.is_normalized("NFC", name)
        assert display_filename(name) == name
    assert display_filename("e\u202a\u0301.wav") == "\u00e9.wav"
