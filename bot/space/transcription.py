"""One recording through the product's steps, its windows decoded in one call.

On ZeroGPU every decode call asks the scheduler for a GPU, so the file is
cut into the product's pause-cut windows first and the windows are decoded
together; merging and post-processing then run as in
POST /v1/audio/transcriptions. The result is the timed segments.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from reading import Line
from sokhan.config import get_settings
from sokhan.core.audio import iter_mono_16k_blocks
from sokhan.core.chunking import DEFAULT_OVERLAP_SECONDS, iter_chunks
from sokhan.core.merge import merge_chunks
from sokhan.core.postprocess import postprocess_segments
from sokhan.core.transcribe import Segment

SAMPLE_RATE = 16000

Decode = Callable[[list[np.ndarray], str], Sequence[Sequence[Segment]]]


class TooLong(Exception):
    def __init__(self, limit_seconds: float) -> None:
        super().__init__(f"the audio is longer than {limit_seconds:g} seconds")
        self.limit_seconds = limit_seconds


def cut_windows(
    path: str | Path, max_seconds: float
) -> tuple[list[np.ndarray], list[float], float]:
    """The windows of a file, their start times and the audio length in seconds.

    Raises TooLong as soon as a window ends after ``max_seconds``, so an
    overlong file is never decoded in full.
    """
    windows: list[np.ndarray] = []
    starts: list[float] = []
    end = 0.0
    chunks = iter_chunks(
        iter_mono_16k_blocks(path), SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS
    )
    for chunk in chunks:
        if chunk.end > max_seconds:
            raise TooLong(max_seconds)
        windows.append(chunk.samples)
        starts.append(chunk.start)
        end = chunk.end
    return windows, starts, end


def segments(
    path: str | Path, decode: Decode, max_seconds: float, language: str = "fa"
) -> list[Line]:
    """The post-processed, timed segments of a file; ``decode`` turns windows into segments."""
    windows, starts, duration = cut_windows(path, max_seconds)
    if not windows:
        return []
    return finish(decode(windows, language), starts, duration)


def pair(first: Path, second: Path, decode: Decode, max_seconds: float) -> list[list[Line]]:
    """Share one allocation, never a window, VAD pass or timestamp origin."""
    recordings = [cut_windows(path, max_seconds) for path in (first, second)]
    windows = [window for chunks, _, _ in recordings for window in chunks]
    decoded = decode(windows, "fa") if windows else []
    if len(decoded) != len(windows):
        raise ValueError("incomplete paired decode")
    results = []
    offset = 0
    for chunks, starts, duration in recordings:
        end = offset + len(chunks)
        results.append(finish(decoded[offset:end], starts, duration) if chunks else [])
        offset = end
    return results


def finish(
    decoded: Sequence[Sequence[Segment]], starts: list[float], duration: float
) -> list[Line]:
    if len(decoded) != len(starts):
        raise ValueError("missing or extra decoded window")
    merged = merge_chunks([list(row) for row in decoded], starts, DEFAULT_OVERLAP_SECONDS, duration)
    settings = get_settings()
    polished = postprocess_segments(merged, settings)
    return [
        Line(
            start=part.start,
            end=part.end,
            text=part.text,
            raw_text=source.text,
            confidence=part.confidence,
            review=part.confidence is not None
            and part.confidence < settings.low_confidence_threshold,
            speaker=part.speaker,
        )
        for source, part in zip(merged, polished, strict=True)
    ]


# The GPU time asked of ZeroGPU: loading the model plus a margin per audio second.
GPU_LOAD_SECONDS = 15
GPU_SECONDS_PER_AUDIO_SECOND = 0.08


def gpu_seconds(windows: Sequence[np.ndarray]) -> int:
    """What a decode call requests from ZeroGPU.

    The scheduler refuses a request larger than the caller's remaining
    quota, whatever the call would really take, so the estimate stays close
    to the real cost.
    """
    audio_seconds = sum(len(window) for window in windows) / SAMPLE_RATE
    return int(GPU_LOAD_SECONDS + GPU_SECONDS_PER_AUDIO_SECOND * audio_seconds)


def audio_seconds_within(gpu_seconds_left: int) -> int:
    """The longest recording whose request still fits in ``gpu_seconds_left``.

    One GPU second is held back for the overlap of windows cut without a
    pause, which is decoded twice, and for rounding.
    """
    spare = gpu_seconds_left - GPU_LOAD_SECONDS - 1
    return max(0, int(spare / GPU_SECONDS_PER_AUDIO_SECOND))
