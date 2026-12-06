"""Transcript post-processing shared by every transcription path.

The queued pipeline (``POST /jobs``) and the synchronous OpenAI-compatible
endpoint must turn the same audio into the same text, so both call
:func:`postprocess_segments`: rule-based punctuation restoration first, then
the orthographic Persian polish — each behind its own setting
(``PUNCTUATION_ENABLED``, ``FA_POLISH``).
"""

from collections.abc import Sequence
from dataclasses import replace

from sokhan.config import Settings
from sokhan.core.fa_polish import polish_transcript
from sokhan.core.punctuation import restore_punctuation
from sokhan.core.transcribe import Segment


def postprocess_text(text: str, settings: Settings) -> str:
    if settings.punctuation_enabled:
        text = restore_punctuation(text)
    if settings.fa_polish:
        text = polish_transcript(text)
    return text


def postprocess_segments(segments: Sequence[Segment], settings: Settings) -> list[Segment]:
    """Return post-processed copies of the segments (inputs are untouched)."""
    if not (settings.punctuation_enabled or settings.fa_polish):
        return list(segments)
    return [replace(segment, text=postprocess_text(segment.text, settings)) for segment in segments]
