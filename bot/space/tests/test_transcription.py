"""The Space's transcription path with a stand-in for the GPU decode."""

import sys
import wave
from pathlib import Path

import numpy as np
import pytest

SPACE_DIR = Path(__file__).resolve().parents[1]
if str(SPACE_DIR) not in sys.path:
    sys.path.insert(0, str(SPACE_DIR))

pytest.importorskip("faster_whisper")  # sokhan.core.audio decodes with it

import transcription  # noqa: E402
from sokhan.core.transcribe import Segment  # noqa: E402

RATE = transcription.SAMPLE_RATE


def _write_speech_with_pauses(path: Path, seconds: float) -> None:
    moments = np.arange(int(seconds * RATE))
    tone = 0.3 * np.sin(2 * np.pi * 220 * moments / RATE)
    # Two seconds of sound, one of silence, so the chunker finds pauses.
    tone[(moments // RATE) % 3 == 2] = 0.0
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((tone * 32767).astype("<i2").tobytes())


def test_all_windows_go_to_one_decode_call_and_come_back_merged_and_timed(tmp_path):
    path = tmp_path / "talk.wav"
    _write_speech_with_pauses(path, 70.0)
    calls = []

    def decode(windows, language):
        calls.append((len(windows), language))
        return [[Segment(start=0.5, end=1.5, text=f"بخش {index}")] for index in range(len(windows))]

    found = transcription.segments(path, decode, max_seconds=300)

    assert len(calls) == 1
    windows, language = calls[0]
    assert windows >= 3 and language == "fa"
    assert len(found) == windows
    # Window-local times become file times, in order.
    starts = [segment.start for segment in found]
    assert starts == sorted(starts) and starts[0] == 0.5 and found[-1].end <= 70.0


def test_a_file_over_the_limit_is_refused_without_decoding(tmp_path):
    path = tmp_path / "long.wav"
    _write_speech_with_pauses(path, 90.0)

    def decode(windows, language):
        raise AssertionError("an overlong file must not reach the GPU")

    with pytest.raises(transcription.TooLong):
        transcription.segments(path, decode, max_seconds=60)


def test_the_gpu_request_grows_with_the_audio():
    minute = [np.zeros(60 * RATE, dtype=np.float32)]
    assert transcription.gpu_seconds(minute) == 19
    assert transcription.gpu_seconds(minute * 5) == 39


@pytest.mark.parametrize("left", [20, 39, 60, 299])
def test_the_recording_offered_from_what_is_left_fits_in_it(left):
    seconds = transcription.audio_seconds_within(left)
    assert seconds > 0
    # One GPU second stays spare for overlapping windows and rounding.
    assert transcription.gpu_seconds([np.zeros(seconds * RATE)]) <= left - 1


def test_what_is_left_is_turned_into_seconds_of_audio():
    assert transcription.audio_seconds_within(39) == 287
    # Not even the model load fits.
    assert transcription.audio_seconds_within(16) == 0
    assert transcription.audio_seconds_within(9) == 0


def test_fixture_keeps_recordings_separate_in_one_call():
    import bot_fixture

    directory = SPACE_DIR.parents[1] / "benchmarks" / "data" / "clips"
    fingerprint = bot_fixture.fingerprint(bot_fixture.recordings(directory))
    calls = []

    def decode(windows, language):
        calls.append((len(windows), language))
        return [[Segment(0, 0.5, "سلام")], [], [Segment(0, 0.5, "سلام")]] + [[]] * 34, "stub"

    with pytest.raises(ValueError, match="fixture differs"):
        bot_fixture.measure(directory, "stale", decode, "stub")
    assert not calls
    result = bot_fixture.measure(directory, fingerprint, decode, "stub")
    assert calls == [(37, "fa")]
    transcripts = [clip["raw_hypothesis"] for clip in result["per_clip"]]
    assert len(transcripts) == 37 and transcripts[0] == transcripts[2] != ""
    assert transcripts[1] == ""
    with pytest.raises(ValueError, match="shorter"):
        bot_fixture.measure(directory, fingerprint, lambda windows, language: ([], "stub"), "stub")


def test_pair_preserves_timestamps_across_a_multichunk_boundary(tmp_path):
    first, second = tmp_path / "a.wav", tmp_path / "b.wav"
    _write_speech_with_pauses(first, 41)
    _write_speech_with_pauses(second, 5)
    calls = []

    def decode(windows, language):
        calls.append(len(windows))
        return [[Segment(0.25, 1.5, str(i))] for i in range(len(windows))]

    left, right = transcription.pair(first, second, decode, 60)
    assert calls == [len(left) + 1]
    assert len(left) >= 2 and left[-1].start > 1.5
    assert len(right) == 1 and right[0].start == 0.25
    with pytest.raises(transcription.TooLong):
        transcription.pair(first, second, decode, 10)
    assert len(calls) == 1
    with pytest.raises(ValueError, match="incomplete"):
        transcription.pair(first, second, lambda windows, language: [[]], 60)


def test_raw_and_review_survive_the_merge_without_marking_missing_scores():
    found = transcription.finish(
        [
            [
                Segment(0, 1, "میروم", confidence=0.89),
                Segment(1, 2, "سلام", confidence=0.9),
                Segment(2, 3, "خوبی", confidence=None),
            ]
        ],
        [0],
        3,
    )
    assert [line.review for line in found] == [True, False, False]
    assert found[0].raw_text == "میروم" and found[0].text == "می‌روم."
    assert found[0].confidence == 0.89


def test_ogg_opus_conditions_run_on_the_same_public_clips_in_one_call():
    import bot_fixture

    directory = SPACE_DIR.parents[1] / "benchmarks" / "data" / "clips"
    fingerprint = bot_fixture.fingerprint(bot_fixture.recordings(directory))
    calls = []

    def decode(windows, language):
        calls.append((len(windows), language))
        return [[Segment(0, 0.5, "سلام", confidence=0.75)] for _ in windows], "stub"

    result = bot_fixture.measure(directory, fingerprint, decode, "stub", voice=True)
    assert calls == [(148, "fa")]
    assert len(result["per_clip"]) == 148
    for offset in range(0, 148, 4):
        group = result["per_clip"][offset : offset + 4]
        assert len({item["audio"] for item in group}) == 1
        assert len({item["pcm_sha256"] for item in group}) == 4
        assert [item["variant"] for item in group] == list(bot_fixture.VARIANTS)
        assert all(item["lines"][0]["review"] for item in group)
