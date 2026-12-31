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


def test_all_windows_go_to_one_decode_call_and_come_back_merged(tmp_path):
    path = tmp_path / "talk.wav"
    _write_speech_with_pauses(path, 70.0)
    calls = []

    def decode(windows, language):
        calls.append((len(windows), language))
        return [[Segment(start=0.5, end=1.5, text=f"بخش {index}")] for index in range(len(windows))]

    text = transcription.transcribe(path, decode, max_seconds=300)

    assert len(calls) == 1
    windows, language = calls[0]
    assert windows >= 3 and language == "fa"
    assert text.count("بخش") == windows


def test_a_file_over_the_limit_is_refused_without_decoding(tmp_path):
    path = tmp_path / "long.wav"
    _write_speech_with_pauses(path, 90.0)

    def decode(windows, language):
        raise AssertionError("an overlong file must not reach the GPU")

    with pytest.raises(transcription.TooLong):
        transcription.transcribe(path, decode, max_seconds=60)


def test_the_gpu_request_grows_with_the_audio():
    minute = [np.zeros(60 * RATE, dtype=np.float32)]
    assert transcription.gpu_seconds(minute) == 19
    assert transcription.gpu_seconds(minute * 5) == 39
