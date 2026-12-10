"""Split long audio into windows the engine can decode, cut at pauses.

Whisper decodes at most 30 seconds at a time, so a recording is split into
windows. A window that ends in the middle of a word loses or garbles that
word, and the next window hears it again. Each window is therefore cut in
the longest pause of its last ten seconds (`find_pause`), the likeliest
boundary between two sentences, and the two windows share no audio, so
nothing is transcribed twice. Only when a window holds no pause at all
(continuous speech or noise) is it cut at full length with a small overlap,
which the merge step uses to repair the seam.

Two entry points share one behaviour: `chunk_samples` slices an in-memory
array (legacy, and required by the diarizers), `iter_chunks` consumes a
block iterator lazily so the audio can be decoded while transcribing - peak
memory is one window, not the file. `test_streaming.py` proves the two
produce identical chunks.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

import numpy as np

DEFAULT_WINDOW_SECONDS = 30.0
DEFAULT_OVERLAP_SECONDS = 1.0

# Tails shorter than this are folded into the previous chunk instead of
# emitting a tiny sliver that Whisper struggles with.
MIN_TAIL_SECONDS = 2.0

# Pause search: the last PAUSE_SEARCH_SECONDS of a window are scanned in
# 25 ms frames; the frame level is averaged over 200 ms so the short gap
# between two words does not count, and a stretch at most 10 % as loud as
# the window's speech (its 90th-percentile frame) is a pause. A window
# quieter than _SILENCE_FLOOR holds no speech worth protecting.
PAUSE_SEARCH_SECONDS = 10.0
_PAUSE_FRAME_SECONDS = 0.025
_PAUSE_SMOOTHING_FRAMES = 8
_PAUSE_RELATIVE_LEVEL = 0.1
_SILENCE_FLOOR = 1e-4


@dataclass(frozen=True)
class Chunk:
    """One window of samples; `start`/`end` are file-global seconds."""

    start: float
    end: float
    samples: np.ndarray

    @property
    def duration(self) -> float:
        return self.end - self.start


def find_pause(
    window: np.ndarray, sample_rate: int, search_seconds: float = PAUSE_SEARCH_SECONDS
) -> int | None:
    """Sample offset of the longest pause in the last `search_seconds` of `window`.

    A long pause is the likeliest end of a sentence, a short one often a
    breath inside it; of equally long pauses the latest wins, which keeps
    the window long. The offset is the middle of the quiet stretch, so both
    neighbouring windows keep a little silence. None when the window has no
    speech or no pause in the searched part.
    """
    frame = max(1, int(round(_PAUSE_FRAME_SECONDS * sample_rate)))
    frames = len(window) // frame
    if frames < _PAUSE_SMOOTHING_FRAMES * 2:
        return None
    blocks = window[: frames * frame].astype(np.float64).reshape(frames, frame)
    level = np.sqrt(np.mean(blocks * blocks, axis=1))
    speech = float(np.percentile(level, 90))
    if speech < _SILENCE_FLOOR:
        return None
    kernel = np.ones(_PAUSE_SMOOTHING_FRAMES) / _PAUSE_SMOOTHING_FRAMES
    smoothed = np.convolve(level, kernel, mode="same")
    first = max(0, frames - int(round(search_seconds * sample_rate / frame)))
    quiet = (smoothed[first:] <= _PAUSE_RELATIVE_LEVEL * speech).astype(np.int8)
    if not quiet.any():
        return None
    # Runs of consecutive quiet frames as [start, end) pairs; pick the
    # longest, the latest among equals, and cut at its middle frame.
    edges = np.flatnonzero(np.diff(np.concatenate(([0], quiet, [0]))))
    starts, ends = edges[0::2], edges[1::2]
    lengths = ends - starts
    best = len(lengths) - 1 - int(np.argmax(lengths[::-1]))
    middle = first + (int(starts[best]) + int(ends[best]) - 1) // 2
    return middle * frame + frame // 2


def _validate(window_seconds: float, overlap_seconds: float, sample_rate: int) -> tuple[int, int]:
    if overlap_seconds < 0 or overlap_seconds >= window_seconds:
        raise ValueError("overlap must be >= 0 and smaller than the window")
    window = int(round(window_seconds * sample_rate))
    overlap = int(round(overlap_seconds * sample_rate))
    if window - overlap <= 0:
        raise ValueError("window must be larger than overlap")
    return window, overlap


def _plan_window(
    window_samples: np.ndarray, sample_rate: int, overlap: int, cut_at_pauses: bool
) -> tuple[int, int]:
    """(length of this chunk, offset where the next chunk starts) for a full window."""
    cut = find_pause(window_samples, sample_rate) if cut_at_pauses else None
    if cut is not None:
        return cut, cut  # cut in silence: the next window starts right there
    return len(window_samples), len(window_samples) - overlap


def chunk_samples(
    samples: np.ndarray,
    sample_rate: int,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
    overlap_seconds: float = DEFAULT_OVERLAP_SECONDS,
    *,
    cut_at_pauses: bool = True,
) -> list[Chunk]:
    """Slice mono samples into windows covering the whole file.

    A window that is not the last one is cut at its latest pause; without a
    pause it keeps its full length and overlaps the next by
    `overlap_seconds`.
    """
    window, overlap = _validate(window_seconds, overlap_seconds, sample_rate)
    total_samples = len(samples)
    if total_samples == 0:
        return []

    min_tail = int(round(MIN_TAIL_SECONDS * sample_rate))
    chunks: list[Chunk] = []
    start = 0
    while start < total_samples:
        remaining = total_samples - start
        if chunks and remaining < min(min_tail, window - overlap + 1):
            # Fold the short tail into the previous chunk (which already
            # holds any overlap, so nothing is lost).
            previous = chunks[-1]
            new_start = int(round(previous.start * sample_rate))
            chunks[-1] = replace(
                previous,
                end=total_samples / sample_rate,
                samples=samples[new_start:total_samples],
            )
            break
        if remaining <= window:
            chunks.append(
                Chunk(
                    start=start / sample_rate,
                    end=total_samples / sample_rate,
                    samples=samples[start:total_samples],
                )
            )
            break
        length, advance = _plan_window(
            samples[start : start + window], sample_rate, overlap, cut_at_pauses
        )
        chunks.append(
            Chunk(
                start=start / sample_rate,
                end=(start + length) / sample_rate,
                samples=samples[start : start + length],
            )
        )
        start += advance
    return chunks


def iter_chunks(
    blocks: Iterable[np.ndarray],
    sample_rate: int,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
    overlap_seconds: float = DEFAULT_OVERLAP_SECONDS,
    *,
    cut_at_pauses: bool = True,
) -> Iterator[Chunk]:
    """Streaming equivalent of `chunk_samples` over a block iterator.

    `blocks` are float32 mono slices of one long recording (from
    `iter_mono_16k_blocks`). A window is planned once more than a full
    window of audio has arrived beyond its start - then it cannot be the
    last chunk, exactly the condition under which `chunk_samples` looks for
    a pause. It is released once its successor can no longer be folded into
    it, i.e. once `threshold` samples exist beyond the successor's start; a
    final stretch shorter than MIN_TAIL_SECONDS is glued onto the previous
    window, as in the batch version.
    """
    window, overlap = _validate(window_seconds, overlap_seconds, sample_rate)
    threshold = min(int(round(MIN_TAIL_SECONDS * sample_rate)), window - overlap + 1)

    buf: np.ndarray = np.zeros(0, dtype=np.float32)
    buf_start = 0  # global sample index of buf[0]
    next_start = 0  # global sample index where the next chunk begins
    candidate: Chunk | None = None  # built but held until release is safe
    candidate_end = 0  # global sample index where the candidate ends

    def build() -> None:
        nonlocal candidate, candidate_end, buf, buf_start, next_start
        if candidate is not None or (buf_start + buf.size) - next_start <= window:
            return
        offset = next_start - buf_start
        length, advance = _plan_window(
            buf[offset : offset + window], sample_rate, overlap, cut_at_pauses
        )
        candidate = Chunk(
            start=next_start / sample_rate,
            end=(next_start + length) / sample_rate,
            samples=buf[offset : offset + length],
        )
        candidate_end = next_start + length
        next_start += advance
        buf = buf[next_start - buf_start :]
        buf_start = next_start

    for block in blocks:
        block = np.asarray(block, dtype=np.float32)
        buf = block if buf.size == 0 else np.concatenate([buf, block])
        build()
        # The chunk after `candidate` folds only if fewer than `threshold`
        # samples would remain for it; once that many have arrived we know
        # it will not, so the candidate is safe to release.
        while candidate is not None and (buf_start + buf.size) - next_start >= threshold:
            yield candidate
            candidate = None
            build()

    total = buf_start + buf.size
    if candidate is not None:
        if total - next_start < threshold:
            # The tail is too short to stand alone: fold it into the
            # candidate, exactly as chunk_samples folds its last chunk. The
            # buffer may begin inside the candidate (the overlap of a cut
            # made without a pause); only what follows the candidate is new.
            tail = buf[candidate_end - buf_start :]
            samples = np.concatenate([candidate.samples, tail]) if tail.size else candidate.samples
            yield replace(candidate, end=total / sample_rate, samples=samples)
            return
        yield candidate
    if buf.size:
        # Whatever remains after the released candidate is at least
        # `threshold` samples (the release rule guarantees it), so the batch
        # chunker over the remainder cannot fold into an already-yielded
        # chunk - its own tail folding stays internal.
        for chunk in chunk_samples(
            buf, sample_rate, window_seconds, overlap_seconds, cut_at_pauses=cut_at_pauses
        ):
            yield Chunk(
                start=chunk.start + buf_start / sample_rate,
                end=chunk.end + buf_start / sample_rate,
                samples=chunk.samples,
            )
