"""The TinyASR engine without its native library: specs, words, segments, engine choice."""

import numpy as np
import pytest
from sokhan.config import get_settings
from sokhan.core import tinyasr, transcribe


@pytest.fixture()
def settings_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()
    transcribe.set_transcriber(None)


def test_a_spec_names_a_language_pack_at_a_hub_commit():
    assert tinyasr.parse_spec("tinyasr:en-fa@0b8ad96c") == ("en-fa", "0b8ad96c")


@pytest.mark.parametrize("spec", ["tinyasr:fa", "tinyasr:@0b8ad96c", "fa@0b8ad96c", "tinyasr:fa@"])
def test_a_spec_without_a_pack_or_a_commit_is_refused(spec):
    with pytest.raises(ValueError):
        tinyasr.parse_spec(spec)


def test_words_are_joined_with_spaces_unless_marked():
    words = [
        {"text": "سلام،", "start": 0.1, "end": 0.5},
        {"text": "خوبی", "start": 0.6, "end": 1.0},
        {"text": "؟", "start": 1.0, "end": 1.0, "join": True},
    ]

    assert tinyasr.join_words(words) == "سلام، خوبی؟"
    assert tinyasr.join_words([]) == ""


def test_each_decoded_piece_becomes_a_segment_in_window_time():
    pieces = [
        [
            {"text": "سلام،", "start": 0.12, "end": 0.5},
            {"text": "خوبی؟", "start": 0.6, "end": 1.04},
        ],
        [],
        [{"text": "ممنون.", "start": 1.6, "end": 2.2}],
    ]

    segments = tinyasr.pieces_to_segments(pieces)

    assert [(s.start, s.end, s.text, s.confidence) for s in segments] == [
        (0.12, 1.04, "سلام، خوبی؟", None),
        (1.6, 2.2, "ممنون.", None),
    ]


def test_a_job_that_leaves_the_language_open_is_decoded_in_persian():
    assert tinyasr.choose_language("auto", ["en", "fa"]) == "fa"
    assert tinyasr.choose_language("", ["fa"]) == "fa"
    assert tinyasr.choose_language("en", ["en", "fa"]) == "en"
    assert tinyasr.choose_language("auto", ["en", "ru"]) == "en"


class _Engine:
    languages = ["fa"]

    def __init__(self):
        self.calls = []

    def pieces(self, samples, language):
        self.calls.append((len(samples), language))
        return [[{"text": "سلام", "start": 0.0, "end": 0.4}]]


def test_the_pack_is_loaded_once_and_each_window_becomes_segments(settings_env, tmp_path):
    loads = []
    engine = _Engine()

    def fetch(pack, revision, directory):
        loads.append((pack, revision, directory))
        return directory / "fa.tzf", directory / "silero_vad.onnx", {}

    settings_env.setattr(tinyasr, "fetch_model", fetch)
    settings_env.setattr(tinyasr, "TinyAsr", lambda library, model, vad, threads: engine)
    transcriber = tinyasr.TinyAsrTranscriber(library="/opt/libtinyasr.so")

    first = transcriber.transcribe(np.zeros(16000, dtype=np.float32), 16000, "auto")
    transcriber.transcribe(np.zeros(8000, dtype=np.float32), 16000, "fa")

    assert [segment.text for segment in first] == ["سلام"]
    assert engine.calls == [(16000, "fa"), (8000, "fa")]
    directory = tmp_path / "models" / "tinyasr" / tinyasr.PINNED_REVISION
    assert loads == [("fa", tinyasr.PINNED_REVISION, directory)]


def test_other_sample_rates_and_a_missing_library_are_refused(settings_env):
    with pytest.raises(ValueError, match="16000 Hz"):
        tinyasr.TinyAsrTranscriber(library="/opt/libtinyasr.so").transcribe(
            np.zeros(10, dtype=np.float32), 8000, "fa"
        )
    with pytest.raises(RuntimeError, match="TINYASR_LIBRARY"):
        tinyasr.TinyAsrTranscriber(library="").transcribe(
            np.zeros(10, dtype=np.float32), 16000, "fa"
        )


def test_engine_selects_the_transcriber_and_names_it(settings_env):
    settings_env.setenv("ENGINE", "tinyasr")
    settings_env.setenv("TINYASR_PACK", "en-fa")
    get_settings.cache_clear()
    transcribe.set_transcriber(None)

    assert isinstance(transcribe.get_transcriber(), tinyasr.TinyAsrTranscriber)
    assert transcribe.get_transcriber().pack == "en-fa"
    assert transcribe.engine_name(get_settings()) == "tinyasr:en-fa"

    settings_env.setenv("ENGINE", "whisper")
    get_settings.cache_clear()
    transcribe.set_transcriber(None)

    assert isinstance(transcribe.get_transcriber(), transcribe.FasterWhisperTranscriber)
    assert transcribe.engine_name(get_settings()) == get_settings().whisper_model_size
