"""One recording through the product's steps, its windows decoded in one call.

On ZeroGPU every decode call asks the scheduler for a GPU, so the file is
cut into the product's pause-cut windows first and the windows are decoded
together; merging and post-processing then run as in
POST /v1/audio/transcriptions.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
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


def transcribe(path: str | Path, decode: Decode, max_seconds: float, language: str = "fa") -> str:
    """The post-processed transcript of a file; ``decode`` turns windows into segments."""
    windows, starts, duration = cut_windows(path, max_seconds)
    if not windows:
        return ""
    decoded = [list(segments) for segments in decode(windows, language)]
    merged = merge_chunks(decoded, starts, DEFAULT_OVERLAP_SECONDS, duration)
    segments = postprocess_segments(merged, get_settings())
    return " ".join(segment.text for segment in segments).strip()


def gpu_seconds(windows: Sequence[np.ndarray]) -> int:
    """The GPU time to ask ZeroGPU for: loading the model plus a margin per audio second.

    The scheduler refuses a call whose request exceeds the caller's
    remaining quota, so the estimate stays close to the real cost.
    """
    audio_seconds = sum(len(window) for window in windows) / SAMPLE_RATE
    return int(15 + 0.08 * audio_seconds)
