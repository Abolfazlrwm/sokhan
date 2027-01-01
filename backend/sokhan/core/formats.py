"""Export formats: plain text, SRT/VTT subtitles, JSON and DOCX documents.

python-docx is imported by the Word export alone: the bot Space bundles
this module for its SRT subtitles and does not install it.
"""

import io
import json
import re
from collections.abc import Sequence
from html import escape
from typing import Any, Protocol


class TranscriptLike(Protocol):
    """Anything with segment fields — core segments and DB rows both qualify."""

    start: float
    end: float
    text: str
    speaker: str | None
    confidence: float | None


# Prefix/suffix marking segments the model itself was unsure about (see
# `low_confidence_below` on the exporters). A plain text glyph, kept out of
# the way of subtitle players and Word reviews alike.
REVIEW_MARK = "⚠"


def _effective_confidence(segment: TranscriptLike) -> float | None:
    # A model score describes its own words, never a human replacement.
    return None if getattr(segment, "original_text", None) is not None else segment.confidence


def _review_prefix(confidence: float | None, low_confidence_below: float | None) -> str:
    flagged = (
        low_confidence_below is not None
        and confidence is not None
        and confidence < low_confidence_below
    )
    return f"{REVIEW_MARK} " if flagged else ""


def _cue_text(text: str) -> str:
    """One subtitle line: whitespace runs (line breaks included) become spaces.

    A blank line ends a cue in both SRT and WebVTT, so recognized text with
    an embedded blank line used to split one cue into a cue plus garbage
    that players drop or misparse. ``<``, ``>`` and ``&`` are escaped, which
    also keeps the WebVTT-reserved ``-->`` out of cue text.
    """
    return escape(" ".join(text.split()) or "...", quote=False)


def _cue_speaker(speaker: str | None) -> str:
    """Keep a speaker label on one line; an empty label needs no decoration."""
    return escape(" ".join((speaker or "").split()), quote=False)


def format_srt_timestamp(seconds: float) -> str:
    """Render seconds as an SRT timecode (HH:MM:SS,mmm).

    Negative values clamp to zero so a stray Whisper timestamp can never
    produce an invalid subtitle.
    """
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def to_txt(segments: Sequence[TranscriptLike]) -> str:
    """Plain transcript: one segment per line, in order."""
    return "\n".join(segment.text for segment in segments).strip()


def to_srt(
    segments: Sequence[TranscriptLike],
    *,
    low_confidence_below: float | None = None,
) -> str:
    """SubRip subtitles with one numbered block per segment.

    Segments whose `confidence` falls below `low_confidence_below` get a `⚠`
    prefix so human reviewers spot them in the player.
    """
    blocks: list[str] = []
    for position, segment in enumerate(segments, start=1):
        start = format_srt_timestamp(segment.start)
        end = format_srt_timestamp(segment.end)
        text = _cue_text(segment.text)
        speaker = _cue_speaker(segment.speaker)
        speaker_prefix = f"[{speaker}] " if speaker else ""
        review = _review_prefix(_effective_confidence(segment), low_confidence_below)
        blocks.append(f"{position}\n{start} --> {end}\n{speaker_prefix}{review}{text}\n")
    return "\n".join(blocks)


def format_vtt_timestamp(seconds: float) -> str:
    """Render seconds as a WebVTT timecode (HH:MM:SS.mmm — dot milliseconds)."""
    return format_srt_timestamp(seconds).replace(",", ".")


def to_vtt(
    segments: Sequence[TranscriptLike],
    *,
    low_confidence_below: float | None = None,
) -> str:
    """WebVTT subtitles; speakers use the VTT voice tag."""
    lines = ["WEBVTT", ""]
    for segment in segments:
        start = format_vtt_timestamp(segment.start)
        end = format_vtt_timestamp(segment.end)
        text = _cue_text(segment.text)
        speaker = _cue_speaker(segment.speaker)
        voice = f"<v {speaker}> " if speaker else ""
        review = _review_prefix(_effective_confidence(segment), low_confidence_below)
        lines.append(f"{start} --> {end}")
        lines.append(f"{voice}{review}{text}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def to_json_transcript(
    segments: Sequence[TranscriptLike],
    *,
    filename: str = "",
    language: str = "",
    duration_seconds: float = 0.0,
) -> str:
    """Machine-readable transcript: metadata plus one object per segment.

    Each segment carries its `confidence` (the model's mean word
    probability, rounded to three decimals, or null) so downstream tools can
    rank spans for human review themselves.
    """
    payload = {
        "filename": filename,
        "language": language,
        "duration_seconds": round(max(0.0, duration_seconds), 3),
        "text": to_txt(segments),
        "segments": [
            {
                "position": position,
                "edited": getattr(segment, "original_text", None) is not None,
                "start": segment.start,
                "end": segment.end,
                "speaker": segment.speaker,
                "confidence": (
                    round(score, 3)
                    if (score := _effective_confidence(segment)) is not None
                    else None
                ),
                "text": segment.text,
            }
            for position, segment in enumerate(segments, start=1)
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# Characters XML 1.0 cannot carry. python-docx refuses them with a
# ValueError, which made the whole DOCX export fail for one stray byte.
_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
# Strong right-to-left letters (Hebrew, Arabic and the Arabic-script blocks
# Persian uses, presentation forms included) versus strong left-to-right
# ones (Latin, Greek, Cyrillic).
_RTL_LETTER = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
_LTR_LETTER = re.compile(r"[A-Za-z\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff]")
# Children of <w:pPr> that must follow <w:bidi> (ECMA-376 schema order).
_AFTER_BIDI = (
    "w:adjustRightInd",
    "w:snapToGrid",
    "w:spacing",
    "w:ind",
    "w:contextualSpacing",
    "w:mirrorIndents",
    "w:suppressOverlap",
    "w:jc",
    "w:textDirection",
    "w:textAlignment",
    "w:textboxTightWrap",
    "w:outlineLvl",
    "w:divId",
    "w:cnfStyle",
    "w:rPr",
    "w:sectPr",
    "w:pPrChange",
)
_TIMECODE_COLOR = "6B7280"


def xml_safe(text: str) -> str:
    """``text`` without the characters an XML 1.0 document cannot contain."""
    return _XML_INVALID.sub("", text)


def is_right_to_left(text: str) -> bool:
    """Whether ``text`` is mostly written in a right-to-left script."""
    return len(_RTL_LETTER.findall(text)) > len(_LTR_LETTER.findall(text))


def _set_right_to_left(paragraph: Any) -> None:
    """Make a paragraph right-to-left (``<w:bidi/>``): it starts on the right."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    properties = paragraph._p.get_or_add_pPr()
    if properties.find(qn("w:bidi")) is None:
        properties.insert_element_before(OxmlElement("w:bidi"), *_AFTER_BIDI)


def to_docx(
    segments: Sequence[TranscriptLike],
    title: str = "Transcript",
    *,
    low_confidence_below: float | None = None,
    right_to_left: bool | None = None,
) -> bytes:
    """Word document with a heading and one paragraph per segment.

    Persian transcripts become right-to-left paragraphs, so Word starts each
    line on the right and keeps punctuation at the correct end; the
    timecode stays a left-to-right run. ``right_to_left=None`` decides from
    the text itself (Persian, Arabic or Hebrew script outweighing Latin).
    """
    from docx import Document
    from docx.shared import RGBColor

    if right_to_left is None:
        right_to_left = is_right_to_left(" ".join(segment.text for segment in segments) or title)
    document = Document()
    heading = document.add_heading(xml_safe(title), level=1)
    if right_to_left:
        _set_right_to_left(heading)
        for run in heading.runs:
            run.font.rtl = True
    for segment in segments:
        timecode = format_srt_timestamp(segment.start)[:-4]  # HH:MM:SS
        prefix = f"[{segment.speaker}] " if segment.speaker else ""
        review = _review_prefix(_effective_confidence(segment), low_confidence_below)
        paragraph = document.add_paragraph()
        stamp = paragraph.add_run(f"{timecode}  ")
        stamp.font.color.rgb = RGBColor.from_string(_TIMECODE_COLOR)
        body = paragraph.add_run(xml_safe(f"{prefix}{review}{segment.text}"))
        if right_to_left:
            _set_right_to_left(paragraph)
            body.font.rtl = True
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
