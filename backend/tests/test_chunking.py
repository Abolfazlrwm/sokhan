import numpy as np
import pytest
from sokhan.core.chunking import chunk_samples, find_pause

SR = 16000


def samples_for(seconds):
    return np.zeros(int(seconds * SR), dtype=np.float32)


def test_empty_samples_produce_no_chunks():
    assert chunk_samples(np.zeros(0, dtype=np.float32), SR) == []


def test_short_audio_is_single_chunk():
    chunks = chunk_samples(samples_for(5), SR)
    assert len(chunks) == 1
    assert chunks[0].start == 0.0
    assert abs(chunks[0].end - 5.0) < 1e-6


def test_long_audio_windows_overlap_and_cover():
    chunks = chunk_samples(samples_for(75), SR, window_seconds=30, overlap_seconds=1)
    assert chunks[0].start == 0.0
    for first, second in zip(chunks, chunks[1:], strict=False):
        assert abs(second.start - (first.start + 29)) < 1e-6
    assert abs(chunks[-1].end - 75.0) < 1e-6
    assert chunks[0].samples.shape[0] == 30 * SR


def test_tiny_tail_folds_into_previous_chunk():
    # 0.9 s of tail after the first window folds into it instead of
    # producing a 0.9 second sliver.
    chunks = chunk_samples(samples_for(30.9), SR, window_seconds=30, overlap_seconds=1)
    assert len(chunks) == 1
    assert abs(chunks[-1].end - 30.9) < 1e-6
    assert chunks[-1].samples.shape[0] == int(30.9 * SR)


def test_short_but_not_tiny_tail_stays_own_chunk():
    chunks = chunk_samples(samples_for(31.5), SR, window_seconds=30, overlap_seconds=1)
    assert len(chunks) == 2
    assert abs(chunks[1].start - 29.0) < 1e-6
    assert abs(chunks[1].end - 31.5) < 1e-6


def test_invalid_overlap_rejected():
    with pytest.raises(ValueError):
        chunk_samples(samples_for(10), SR, window_seconds=1, overlap_seconds=1)


# ---------------------------------------------------------------- pause cuts


def speech_like(seconds, seed=7, gaps=(0.3, 0.8), words=(1.5, 4.0)):
    """Noise bursts ("utterances") separated by silences, like a recording."""
    rng = np.random.default_rng(seed)
    parts = []
    total = 0
    while total < seconds * SR:
        burst = rng.standard_normal(int(rng.uniform(*words) * SR)).astype(np.float32) * 0.1
        gap = np.zeros(int(rng.uniform(*gaps) * SR), dtype=np.float32)
        parts += [burst, gap]
        total += burst.size + gap.size
    return np.concatenate(parts)[: int(seconds * SR)]


def _is_silent_at(samples, index, radius=80):
    window = samples[max(0, index - radius) : index + radius]
    return float(np.max(np.abs(window))) == 0.0


def _window_with_pauses(pauses):
    """30 s of noise "speech" with silent gaps: {start second: length}."""
    rng = np.random.default_rng(1)
    window = rng.standard_normal(30 * SR).astype(np.float32) * 0.1
    for start, length in pauses.items():
        window[int(start * SR) : int((start + length) * SR)] = 0.0
    return window


def test_find_pause_cuts_in_the_middle_of_the_longest_pause_in_the_tail():
    # A breath late in the window loses to the longer sentence break before
    # it; the even longer pause at 10 s lies outside the searched tail.
    window = _window_with_pauses({10.0: 2.0, 22.0: 0.9, 27.0: 0.4})
    cut = find_pause(window, SR)
    assert cut is not None
    assert abs(cut / SR - 22.45) < 0.05
    assert _is_silent_at(window, cut)


def test_find_pause_prefers_the_latest_of_equally_long_pauses():
    window = _window_with_pauses({21.0: 0.6, 26.0: 0.6})
    cut = find_pause(window, SR)
    assert cut is not None
    assert abs(cut / SR - 26.3) < 0.05


def test_find_pause_cuts_in_silence_of_a_speech_like_window():
    window = speech_like(30)
    cut = find_pause(window, SR)
    assert cut is not None
    assert 20 * SR <= cut < 30 * SR
    assert _is_silent_at(window, cut)


def test_find_pause_ignores_continuous_sound_and_silence():
    t = np.arange(30 * SR) / SR
    tone = (np.sin(2 * np.pi * 220 * t) * 0.3).astype(np.float32)
    assert find_pause(tone, SR) is None
    assert find_pause(np.zeros(30 * SR, dtype=np.float32), SR) is None


def test_find_pause_ignores_the_gap_between_two_words():
    # A 60 ms gap is part of speech, not a pause to cut at.
    rng = np.random.default_rng(3)
    speech = rng.standard_normal(30 * SR).astype(np.float32) * 0.1
    gap_at = 27 * SR
    speech[gap_at : gap_at + int(0.06 * SR)] = 0.0
    assert find_pause(speech, SR) is None


def test_windows_are_cut_in_pauses_and_share_no_audio():
    samples = speech_like(125, seed=11)
    chunks = chunk_samples(samples, SR)
    assert len(chunks) >= 5
    assert chunks[0].start == 0.0
    assert abs(chunks[-1].end - 125.0) < 1e-6
    for first, second in zip(chunks, chunks[1:], strict=False):
        assert first.duration <= 30.0 + 1e-6
        assert abs(second.start - first.end) < 1e-9  # contiguous, no overlap
        assert _is_silent_at(samples, int(round(first.end * SR)))
    rebuilt = np.concatenate([chunk.samples for chunk in chunks])
    assert np.array_equal(rebuilt, samples)


def test_cut_at_pauses_can_be_switched_off():
    samples = speech_like(75, seed=5)
    fixed = chunk_samples(samples, SR, cut_at_pauses=False)
    assert [round(chunk.start, 6) for chunk in fixed] == [0.0, 29.0, 58.0]
