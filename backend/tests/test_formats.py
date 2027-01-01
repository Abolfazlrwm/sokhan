import io
import json
import runpy
import sys

import pytest
from docx import Document
from docx.oxml.ns import qn
from sokhan.core import formats
from sokhan.core.formats import (
    format_srt_timestamp,
    is_right_to_left,
    to_docx,
    to_json_transcript,
    to_srt,
    to_txt,
    to_vtt,
)
from sokhan.core.transcribe import Segment


def test_srt_timestamp_formatting():
    assert format_srt_timestamp(0) == "00:00:00,000"
    assert format_srt_timestamp(3661.5) == "01:01:01,500"
    assert format_srt_timestamp(65.123) == "00:01:05,123"
    assert format_srt_timestamp(-3) == "00:00:00,000"


def test_srt_blocks_are_numbered_and_ordered():
    segments = [Segment(start=0, end=1.5, text="سلام"), Segment(start=2, end=4, text="خداحافظ")]
    srt = to_srt(segments)

    assert srt.startswith("1\n00:00:00,000 --> 00:00:01,500\nسلام")
    assert "2\n00:00:02,000 --> 00:00:04,000\nخداحافظ" in srt


def test_subtitles_do_not_need_python_docx(monkeypatch):
    """The bot Space bundles this module for SRT without installing python-docx."""
    for name in ("docx", "docx.oxml", "docx.oxml.ns", "docx.shared"):
        monkeypatch.setitem(sys.modules, name, None)

    fresh = runpy.run_path(formats.__file__)

    assert fresh["to_srt"]([Segment(start=0, end=1, text="سلام")]).startswith("1\n")


def test_srt_marks_speaker_when_present():
    srt = to_srt([Segment(start=0, end=1, text="متن", speaker="spk_1")])
    assert "[spk_1]" in srt


def test_txt_joins_segments_with_newlines():
    assert (
        to_txt([Segment(start=0, end=1, text="الف"), Segment(start=1, end=2, text="ب")]) == "الف\nب"
    )


def test_docx_contains_title_and_segments():
    data = to_docx(
        [
            Segment(start=0, end=1.5, text="سلام بر تو"),
            Segment(start=2, end=4, text="حالت چطور است"),
        ],
        title="جلسه هفته",
    )
    document = Document(io.BytesIO(data))
    texts = [paragraph.text for paragraph in document.paragraphs]

    assert texts[0] == "جلسه هفته"
    assert any("سلام بر تو" in text for text in texts)
    assert any("حالت چطور است" in text for text in texts)


def test_srt_flags_low_confidence_segments():
    segments = [
        Segment(start=0, end=1, text="مطمئن", confidence=0.9),
        Segment(start=1, end=2, text="نامطمئن", confidence=0.3),
    ]
    srt = to_srt(segments, low_confidence_below=0.5)

    assert "مطمئن" in srt
    assert "⚠ نامطمئن" in srt
    assert "⚠ مطمئن" not in srt


def test_srt_without_threshold_never_flags():
    srt = to_srt([Segment(start=0, end=1, text="متن", confidence=0.1)])
    assert "⚠" not in srt


def test_srt_flags_missing_confidence_only_with_threshold():
    srt = to_srt([Segment(start=0, end=1, text="متن", confidence=None)], low_confidence_below=0.5)
    assert "⚠" not in srt


def test_vtt_flags_low_confidence_segments():
    segments = [Segment(start=0, end=1, text="نامطمئن", confidence=0.2)]
    vtt = to_vtt(segments, low_confidence_below=0.5)
    assert "⚠ نامطمئن" in vtt


def test_docx_flags_low_confidence_segments():
    data = to_docx(
        [Segment(start=0, end=1, text="نامطمئن", confidence=0.2)],
        low_confidence_below=0.5,
    )
    document = Document(io.BytesIO(data))
    assert any("⚠" in paragraph.text for paragraph in document.paragraphs)


def test_json_transcript_carries_confidence():
    payload = json.loads(
        to_json_transcript(
            [
                Segment(start=0, end=1, text="مطمئن", confidence=0.9123456),
                Segment(start=1, end=2, text="بی‌اطمینان"),
            ]
        )
    )

    assert payload["segments"][0]["confidence"] == 0.912
    assert payload["segments"][1]["confidence"] is None


def _bidi(paragraph) -> bool:
    properties = paragraph._p.pPr
    return properties is not None and properties.find(qn("w:bidi")) is not None


def test_persian_docx_paragraphs_are_right_to_left():
    data = to_docx(
        [Segment(start=0, end=1.5, text="سلام بر تو، حالت چطور است؟")], title="جلسهٔ هفته"
    )
    document = Document(io.BytesIO(data))
    heading, line = document.paragraphs[0], document.paragraphs[1]
    assert _bidi(heading) and _bidi(line)
    timecode, body = line.runs
    assert timecode.text.strip() == "00:00:00"
    assert body.font.rtl is True
    assert timecode.font.rtl is not True  # digits stay a left-to-right run


def test_english_docx_stays_left_to_right():
    data = to_docx([Segment(start=0, end=1, text="Hello there, general Kenobi")], title="Meeting")
    document = Document(io.BytesIO(data))
    assert not any(_bidi(paragraph) for paragraph in document.paragraphs)


def test_docx_direction_can_be_forced():
    data = to_docx([Segment(start=0, end=1, text="OK")], right_to_left=True)
    assert _bidi(Document(io.BytesIO(data)).paragraphs[1])


def test_docx_survives_characters_xml_cannot_carry():
    data = to_docx(
        [Segment(start=0, end=1, text="bad\x00byte\x1b and \x0bvertical tab")],
        title="meeting\x1bnotes\ud800",
    )
    document = Document(io.BytesIO(data))
    assert document.paragraphs[0].text == "meetingnotes"
    assert "badbyte and vertical tab" in document.paragraphs[1].text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("سلام دنیا", True),
        ("سلام دوست من، hello", True),
        ("Hello سلام world", False),
        ("שלום עולם", True),
        ("12:30 — 45", False),
        ("", False),
    ],
)
def test_is_right_to_left_counts_strong_letters(text, expected):
    assert is_right_to_left(text) is expected


def test_blank_lines_in_recognized_text_cannot_split_a_cue():
    segments = [
        Segment(start=0, end=1, text="خط اول\n\nخط دوم"),
        Segment(start=1, end=2, text="بعدی\r\n \n --> پایان"),
    ]
    srt = to_srt(segments)
    assert srt.count("\n\n") == 1  # exactly one separator, between the two cues
    assert "1\n00:00:00,000 --> 00:00:01,000\nخط اول خط دوم\n" in srt
    vtt = to_vtt(segments)
    assert vtt.endswith("00:00:01.000 --> 00:00:02.000\nبعدی --&gt; پایان\n")


def test_speaker_names_remain_on_one_line_in_both_subtitle_formats():
    name = "  علی\r\n\n  & سارا --> <الف> "
    segment = Segment(start=0, end=1, text="درود", speaker=name)
    label = "علی &amp; سارا --&gt; &lt;الف&gt;"

    assert to_srt([segment]).splitlines() == [
        "1",
        "00:00:00,000 --> 00:00:01,000",
        f"[{label}] درود",
    ]
    assert to_vtt([segment]).splitlines() == [
        "WEBVTT",
        "",
        "00:00:00.000 --> 00:00:01.000",
        f"<v {label}> درود",
    ]
    assert segment.speaker == name


def test_whitespace_only_speaker_is_omitted_from_subtitles():
    named = Segment(start=0, end=1, text="سلام", speaker=" \r\n \t ")
    plain = Segment(start=0, end=1, text="سلام")
    assert to_srt([named]) == to_srt([plain])
    assert to_vtt([named]) == to_vtt([plain])
