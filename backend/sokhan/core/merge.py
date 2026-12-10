"""Merge per-chunk segments into one clean transcript timeline.

Whisper re-hears `overlap` seconds at every chunk boundary, so duplicated
boundary phrases must be dropped and chunk-local timestamps must be shifted
into file-global time. Timestamps that would run before the start or past the
end of the audio are clamped so SRT output is always valid.
"""

from dataclasses import replace
from difflib import SequenceMatcher

from sokhan.core.persian import normalize_persian
from sokhan.core.transcribe import Segment

SIMILARITY_THRESHOLD = 0.8
MIN_SEGMENT_SECONDS = 0.05


def offset_segments(segments: list[Segment], offset_seconds: float) -> list[Segment]:
    """Shift chunk-local timestamps into file-global time."""
    if offset_seconds == 0:
        return list(segments)
    return [
        Segment(
            start=segment.start + offset_seconds,
            end=segment.end + offset_seconds,
            text=segment.text,
            avg_logprob=segment.avg_logprob,
            confidence=segment.confidence,
            speaker=segment.speaker,
        )
        for segment in segments
    ]


def _texts_similar(left: str, right: str) -> bool:
    return SequenceMatcher(None, left, right).ratio() >= SIMILARITY_THRESHOLD


def _drop_boundary_duplicate(
    merged: list[Segment], incoming: list[Segment], overlap_seconds: float, chunk_start: float
) -> list[Segment]:
    """Drop a duplicated first segment of a chunk when it repeats merged text.

    `merged` holds all confirmed segments; `incoming` is the next chunk's
    offset segments and `chunk_start` its file-global start. If the incoming
    chunk's first segment starts while the last confirmed segment is still
    running, and both say roughly the same thing, keep the higher-confidence
    variant and return the remainder to append.

    The window opens at the chunk start, not one overlap before the last
    segment's end: Whisper's final timestamp can overshoot its 30-second
    window by a few hundredths of a second, and that overshoot used to push
    the window past a re-heard phrase starting exactly at the boundary.
    """
    if not merged or not incoming or overlap_seconds <= 0:
        return incoming
    boundary = merged[-1].end
    first = incoming[0]
    if not (chunk_start <= first.start < boundary):
        return incoming
    # Whisper may segment the same seam differently: the last two or more
    # words of one window reappear at the beginning of the next, followed by
    # NEW speech. Comparing the whole strings either repeats the phrase or
    # (for a high similarity score) throws away its continuation.
    right_words = first.text.split()
    if len(right_words) >= 3 and first.end - boundary >= MIN_SEGMENT_SECONDS:

        def key(word: str) -> str:
            return normalize_persian(word.strip('،؛؟.!?,;:"«»'))

        left_keys = [key(word) for word in merged[-1].text.split()[-32:]]
        right_keys = [key(word) for word in right_words[:32]]
        # Only trim a proper prefix. Leave whole-segment repetitions to the
        # confidence comparison below, including text like "بیا بیا بیا".
        if left_keys != right_keys:
            longest = min(len(left_keys), len(right_keys), len(right_words) - 1)
            for size in range(longest, 1, -1):
                if all(right_keys[:size]) and left_keys[-size:] == right_keys[:size]:
                    suffix = replace(first, start=boundary, text=" ".join(right_words[size:]))
                    return [suffix, *incoming[1:]]
    if not _texts_similar(merged[-1].text, first.text):
        return incoming
    if first.avg_logprob > merged[-1].avg_logprob:
        # The re-heard variant is more confident: replace the original.
        merged.pop()
        return incoming
    return incoming[1:]


def merge_chunks(
    chunk_segments: list[list[Segment]],
    chunk_starts: list[float],
    overlap_seconds: float,
    total_duration: float | None = None,
) -> list[Segment]:
    """Offset each chunk, drop boundary duplicates and clamp timestamps.

    `chunk_starts[i]` is the file-global offset of chunk i.
    """
    if len(chunk_segments) != len(chunk_starts):
        raise ValueError("chunk_segments and chunk_starts must have the same length")

    merged: list[Segment] = []
    for segments, start in zip(chunk_segments, chunk_starts, strict=True):
        shifted = offset_segments(segments, start)
        shifted = _drop_boundary_duplicate(merged, shifted, overlap_seconds, start)
        merged.extend(shifted)

    result: list[Segment] = []
    for segment in merged:
        start = max(0.0, segment.start)
        end = segment.end
        if total_duration is not None:
            end = min(end, total_duration)
        if end - start < MIN_SEGMENT_SECONDS:
            continue
        result.append(
            Segment(
                start=round(start, 3),
                end=round(end, 3),
                text=segment.text,
                avg_logprob=segment.avg_logprob,
                confidence=segment.confidence,
                speaker=segment.speaker,
            )
        )
    # Sorted after clamping: ordering by the raw times put a segment clamped
    # from -1 s to 0 s ahead of one that truly starts at 0 s but ends first.
    ordered = sorted(result, key=lambda item: (item.start, item.end))
    return _without_overlaps(ordered, total_duration)


def _without_overlaps(segments: list[Segment], total_duration: float | None) -> list[Segment]:
    """Make the timeline strictly sequential: no cue starts before the last one ends.

    Two windows that overlap by a second can both report speech there, and a
    subtitle player shows overlapping cues stacked on top of each other. A
    cue that starts early now starts where the previous one ends; one with
    no room left before the end of the audio keeps its words in the
    previous cue rather than losing them.
    """
    timeline: list[Segment] = []
    for segment in segments:
        if timeline and segment.start < timeline[-1].end:
            previous = timeline[-1]
            start = previous.end
            end = round(max(segment.end, start + MIN_SEGMENT_SECONDS), 3)
            if total_duration is not None and end > total_duration:
                timeline[-1] = replace(previous, text=f"{previous.text} {segment.text}")
                continue
            segment = replace(segment, start=start, end=end)
        timeline.append(segment)
    return timeline
