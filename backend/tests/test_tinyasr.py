"""The TinyASR engine without its native library: packs, languages, downloads, defaults."""

import gzip
import hashlib
from pathlib import Path

import huggingface_hub
import numpy as np
import pytest
from sokhan.config import get_settings
from sokhan.core import tinyasr, transcribe

LIBRARY = "/opt/libtinyasr.so"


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


class _Engine:
    def __init__(self, languages):
        self.languages = languages
        self.calls = []

    def pieces(self, samples, language):
        self.calls.append((len(samples), language))
        return [[{"text": f"{language}-text", "start": 0.0, "end": 0.4}]]


class _Lid:
    def __init__(self, heard):
        self.heard = heard
        self.candidates = []

    def detect(self, samples, candidates):
        self.candidates.append(candidates)
        return self.heard


def _fake_packs(monkeypatch):
    loads = []
    engines = {}

    def fetch(pack, revision, directory):
        loads.append((pack, revision, directory))
        return directory / f"{pack}.tzf", directory / "silero_vad.onnx", {}

    def build(library, model, vad, threads):
        pack = Path(model).stem
        engines[pack] = _Engine(pack.split("-"))
        return engines[pack]

    monkeypatch.setattr(tinyasr, "fetch_model", fetch)
    monkeypatch.setattr(tinyasr, "TinyAsr", build)
    return loads, engines


def test_persian_and_english_each_load_their_pack_once(settings_env, tmp_path):
    loads, engines = _fake_packs(settings_env)
    transcriber = tinyasr.TinyAsrTranscriber(library=LIBRARY)

    persian = transcriber.transcribe(np.zeros(16000, dtype=np.float32), 16000, "fa")
    transcriber.transcribe(np.zeros(8000, dtype=np.float32), 16000, "fa")
    english = transcriber.transcribe(np.zeros(4000, dtype=np.float32), 16000, "en")

    assert [segment.text for segment in persian] == ["fa-text"]
    assert [segment.text for segment in english] == ["en-text"]
    assert engines["fa"].calls == [(16000, "fa"), (8000, "fa")]
    assert engines["en-fa"].calls == [(4000, "en")]
    directory = tmp_path / "models" / "tinyasr" / tinyasr.PINNED_REVISION
    assert loads == [
        ("fa", tinyasr.PINNED_REVISION, directory),
        ("en-fa", tinyasr.PINNED_REVISION, directory),
    ]


def test_the_en_fa_pack_decodes_both_languages(settings_env):
    loads, engines = _fake_packs(settings_env)
    transcriber = tinyasr.TinyAsrTranscriber(pack="en-fa", library=LIBRARY)

    transcriber.transcribe(np.zeros(100, dtype=np.float32), 16000, "fa")
    transcriber.transcribe(np.zeros(100, dtype=np.float32), 16000, "en")

    assert [pack for pack, _, _ in loads] == ["en-fa"]
    assert engines["en-fa"].calls == [(100, "fa"), (100, "en")]


def test_auto_decodes_what_tinylid_hears_and_persian_when_it_hears_no_speech(settings_env):
    transcriber = tinyasr.TinyAsrTranscriber(library=LIBRARY)
    samples = np.zeros(16000, dtype=np.float32)

    english = _Lid("en")
    transcriber._tinylid = lambda: english
    assert transcriber.language_of(samples, "auto") == "en"
    assert transcriber.language_of(samples, "") == "en"
    assert english.candidates == [("fa", "en"), ("fa", "en")]

    silent = _Lid(None)
    transcriber._tinylid = lambda: silent
    assert transcriber.language_of(samples, "auto") == "fa"
    assert transcriber.language_of(samples, "fa") == "fa"
    assert len(silent.candidates) == 1


def test_a_language_no_pack_decodes_is_refused(settings_env):
    transcriber = tinyasr.TinyAsrTranscriber(library=LIBRARY)

    assert transcriber.pack_for("fa") == "fa"
    assert transcriber.pack_for("en") == "en-fa"
    with pytest.raises(tinyasr.UnsupportedLanguage, match="ENGINE=whisper"):
        transcriber.pack_for("de")


def test_other_sample_rates_and_a_missing_library_are_refused(settings_env):
    with pytest.raises(ValueError, match="16000 Hz"):
        tinyasr.TinyAsrTranscriber(library=LIBRARY).transcribe(
            np.zeros(10, dtype=np.float32), 8000, "fa"
        )
    with pytest.raises(RuntimeError, match="TINYASR_LIBRARY"):
        tinyasr.TinyAsrTranscriber(library="").transcribe(
            np.zeros(10, dtype=np.float32), 16000, "fa"
        )


def _hub_file(monkeypatch, tmp_path, content):
    packed = tmp_path / "hub" / "fa.tzf.gz"
    packed.parent.mkdir()
    packed.write_bytes(gzip.compress(content))
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda repo, name, revision: packed)
    return hashlib.sha256(packed.read_bytes()).hexdigest()


def test_a_download_at_the_pinned_commit_must_match_its_published_sha256(monkeypatch, tmp_path):
    digest = _hub_file(monkeypatch, tmp_path, b"not the published pack")
    directory = tmp_path / "models"

    with pytest.raises(RuntimeError, match="SHA-256"):
        tinyasr.fetch_file("models/fa.tzf.gz", tinyasr.PINNED_REVISION, directory)
    assert not (directory / "fa.tzf").exists()

    monkeypatch.setitem(tinyasr.PINNED_SHA256, "models/fa.tzf.gz", digest)
    path, found = tinyasr.fetch_file("models/fa.tzf.gz", tinyasr.PINNED_REVISION, directory)
    assert (path, found) == (directory / "fa.tzf", digest)
    assert path.read_bytes() == b"not the published pack"


def test_another_commit_is_not_checked_against_the_pinned_digests(monkeypatch, tmp_path):
    digest = _hub_file(monkeypatch, tmp_path, b"a pack from another commit")

    path, found = tinyasr.fetch_file("models/fa.tzf.gz", "1234567", tmp_path / "models")

    assert found == digest
    assert path.read_bytes() == b"a pack from another commit"


def test_tinyasr_is_the_default_engine_and_whisper_stays_selectable(settings_env):
    transcribe.set_transcriber(None)

    assert isinstance(transcribe.get_transcriber(), tinyasr.TinyAsrTranscriber)
    assert transcribe.engine_name(get_settings()) == "tinyasr:fa"
    assert transcribe.engine_languages(get_settings()) == {"fa", "en", "auto"}

    settings_env.setenv("ENGINE", "whisper")
    get_settings.cache_clear()
    transcribe.set_transcriber(None)

    assert isinstance(transcribe.get_transcriber(), transcribe.FasterWhisperTranscriber)
    assert transcribe.engine_name(get_settings()) == get_settings().whisper_model_size
    assert transcribe.engine_languages(get_settings()) is None
