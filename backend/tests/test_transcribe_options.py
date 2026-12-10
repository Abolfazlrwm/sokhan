"""The engine passes its decoding knobs through to faster-whisper."""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from sokhan.core.transcribe import FasterWhisperTranscriber, segment_confidence


class _CaptureModel:
    """Records the transcribe() kwargs instead of decoding anything."""

    def __init__(self) -> None:
        self.kwargs: dict | None = None

    def transcribe(self, audio, **kwargs):  # noqa: ANN001, ANN003
        self.kwargs = kwargs
        return iter([]), None


def _captured_kwargs(monkeypatch, env: dict[str, str], language: str) -> dict:
    from sokhan.config import get_settings

    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        transcriber = FasterWhisperTranscriber()
        model = _CaptureModel()
        transcriber._model = model  # skip the heavy lazy loader
        transcriber.transcribe(np.zeros(1600, dtype=np.float32), 16000, language)
        assert model.kwargs is not None
        return model.kwargs
    finally:
        get_settings.cache_clear()


def test_beam_size_and_initial_prompt_are_forwarded(monkeypatch):
    kwargs = _captured_kwargs(
        monkeypatch,
        {"WHISPER_BEAM_SIZE": "3", "WHISPER_INITIAL_PROMPT": "واژگان فنی پروژه"},
        language="fa",
    )
    assert kwargs["beam_size"] == 3
    assert kwargs["initial_prompt"] == "واژگان فنی پروژه"
    assert kwargs["vad_filter"] is True
    assert kwargs["language"] == "fa"


def test_default_beam_size_is_five_and_empty_prompt_is_omitted(monkeypatch):
    kwargs = _captured_kwargs(monkeypatch, {"WHISPER_INITIAL_PROMPT": ""}, language="fa")
    assert kwargs["beam_size"] == 5
    assert "initial_prompt" not in kwargs


def test_hotwords_are_forwarded_and_empty_is_omitted(monkeypatch):
    kwargs = _captured_kwargs(
        monkeypatch,
        {"WHISPER_HOTWORDS": "سخن، پیرانشهر، استادیوم آزادی"},
        language="fa",
    )
    assert kwargs["hotwords"] == "سخن، پیرانشهر، استادیوم آزادی"

    kwargs = _captured_kwargs(monkeypatch, {"WHISPER_HOTWORDS": ""}, language="fa")
    assert "hotwords" not in kwargs


def test_auto_language_skips_the_hint(monkeypatch):
    kwargs = _captured_kwargs(monkeypatch, {}, language="auto")
    assert "language" not in kwargs


def test_vad_filter_defaults_on_and_can_be_disabled(monkeypatch):
    kwargs = _captured_kwargs(monkeypatch, {}, language="fa")
    assert kwargs["vad_filter"] is True

    kwargs = _captured_kwargs(monkeypatch, {"WHISPER_VAD_FILTER": "false"}, language="fa")
    assert kwargs["vad_filter"] is False


def test_word_confidence_asks_for_word_timestamps_and_can_be_disabled(monkeypatch):
    kwargs = _captured_kwargs(monkeypatch, {}, language="fa")
    assert kwargs["word_timestamps"] is True

    kwargs = _captured_kwargs(monkeypatch, {"WHISPER_WORD_CONFIDENCE": "false"}, language="fa")
    assert "word_timestamps" not in kwargs


def test_segment_confidence_is_the_mean_word_probability():
    words = [SimpleNamespace(probability=0.9), SimpleNamespace(probability=0.5)]

    assert segment_confidence(words, avg_logprob=-0.1) == pytest.approx(0.7)
    # No words reported (word timestamps off): the window's exp(avg_logprob).
    assert segment_confidence([], avg_logprob=-0.2) == pytest.approx(math.exp(-0.2))
    assert segment_confidence(None, avg_logprob=-0.2) == pytest.approx(math.exp(-0.2))


def test_segments_of_one_window_get_their_own_confidence():
    """faster-whisper copies one avg_logprob to every segment of a window."""

    class _WindowModel:
        def transcribe(self, audio, **kwargs):  # noqa: ANN001, ANN003
            sure = [SimpleNamespace(probability=0.98), SimpleNamespace(probability=0.96)]
            unsure = [SimpleNamespace(probability=0.41), SimpleNamespace(probability=0.62)]
            segments = [
                SimpleNamespace(
                    text="سلام بر تو", start=0.0, end=1.0, avg_logprob=-0.15, words=sure
                ),
                SimpleNamespace(
                    text="حالت چطور است", start=1.0, end=2.0, avg_logprob=-0.15, words=unsure
                ),
            ]
            return iter(segments), None

    transcriber = FasterWhisperTranscriber()
    transcriber._model = _WindowModel()
    segments = transcriber.transcribe(np.zeros(32000, dtype=np.float32), 16000, "fa")

    assert [segment.confidence for segment in segments] == pytest.approx([0.97, 0.515])
    assert [segment.avg_logprob for segment in segments] == [-0.15, -0.15]


def test_drift_guard_does_not_fire_on_clean_decode(monkeypatch):
    """A Persian decode goes through exactly one model call."""
    from sokhan.config import get_settings
    from sokhan.core.transcribe import FasterWhisperTranscriber

    class _PersianModel:
        calls = 0

        def transcribe(self, audio, **kwargs):
            _PersianModel.calls += 1
            seg = type(
                "S", (), {"text": "سلام بر تو همه", "start": 0.0, "end": 1.0, "avg_logprob": -0.2}
            )()
            return iter([seg]), None

    get_settings.cache_clear()
    try:
        transcriber = FasterWhisperTranscriber()
        transcriber._model = _PersianModel()
        segments = transcriber.transcribe(np.zeros(16000, dtype=np.float32), 16000, "fa")
        assert [s.text for s in segments] == ["سلام بر تو همه"]
        assert _PersianModel.calls == 1
    finally:
        get_settings.cache_clear()


def test_drift_guard_retries_and_keeps_the_persian_retry(monkeypatch):
    """A Latin-script decode under a forced fa hint triggers one retry."""
    import logging

    from sokhan.core.transcribe import FasterWhisperTranscriber

    class _DriftModel:
        """First call decodes Icelandic, the deterministic retry is Persian."""

        def __init__(self) -> None:
            self.calls: list[dict] = []

        def transcribe(self, audio, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("temperature") == 0.0:
                text, logprob = "در هر حال اینکارو کردی", -0.3
            else:
                text, logprob = "Er hær hálf einhver kjærði?", -0.8
            seg = type("S", (), {"text": text, "start": 0.0, "end": 2.0, "avg_logprob": logprob})()
            return iter([seg]), None

    logging.disable(logging.WARNING)
    try:
        transcriber = FasterWhisperTranscriber()
        model = _DriftModel()
        transcriber._model = model
        segments = transcriber.transcribe(np.zeros(32000, dtype=np.float32), 16000, "fa")
        assert len(model.calls) == 2, "the guard must retry exactly once"
        assert model.calls[1]["temperature"] == 0.0
        assert model.calls[1]["vad_filter"] is True
        assert model.calls[1]["condition_on_previous_text"] is False
        assert [s.text for s in segments] == ["در هر حال اینکارو کردی"]
    finally:
        logging.disable(logging.NOTSET)


def test_language_guard_is_off_for_unlisted_languages():
    from sokhan.core.transcribe import looks_like_wrong_language

    # English has no script entry: even fully-Latin text never triggers a retry.
    assert looks_like_wrong_language("this is plain english text", "en") is False
    assert looks_like_wrong_language("این یک متن فارسی است", "fa") is False
    assert looks_like_wrong_language("Er hær hálf einhver kjærði?", "fa") is True
    # Too short to judge: no retry either way.
    assert looks_like_wrong_language("OK", "fa") is False
    assert looks_like_wrong_language("", "fa") is False


def test_script_ratio_measures_target_block_share():
    from sokhan.core.transcribe import script_ratio

    fa_blocks = ((0x0600, 0x06FF),)
    assert script_ratio("سلام دنیا", fa_blocks) == 1.0
    assert script_ratio("hello", fa_blocks) == 0.0
    assert 0.0 < script_ratio("سلام hello", fa_blocks) < 1.0
    assert script_ratio("123 !!!", fa_blocks) == 1.0  # no letters: not drift evidence


class _RecordingWhisperModel:
    """Stands in for faster_whisper.WhisperModel and records its arguments."""

    calls: list[tuple[str, dict]] = []

    def __init__(self, model_size_or_path, **kwargs):  # noqa: ANN001, ANN003
        type(self).calls.append((model_size_or_path, kwargs))


def _loaded_with(monkeypatch, env: dict[str, str], **engine_kwargs) -> tuple[str, dict]:
    import faster_whisper
    from sokhan.config import get_settings

    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(faster_whisper, "WhisperModel", _RecordingWhisperModel)
    _RecordingWhisperModel.calls = []
    get_settings.cache_clear()
    try:
        FasterWhisperTranscriber(**engine_kwargs)._load()
    finally:
        get_settings.cache_clear()
    assert len(_RecordingWhisperModel.calls) == 1
    return _RecordingWhisperModel.calls[0]


def test_unpinned_model_loads_its_main_branch(monkeypatch):
    monkeypatch.delenv("WHISPER_MODEL_REVISION", raising=False)
    model, kwargs = _loaded_with(monkeypatch, {"WHISPER_MODEL_SIZE": "medium"})
    assert model == "medium"
    assert "revision" not in kwargs  # also keeps older faster-whisper releases working
    assert kwargs["compute_type"] == "int8"


def test_configured_revision_is_passed_to_faster_whisper(monkeypatch):
    model, kwargs = _loaded_with(
        monkeypatch,
        {"WHISPER_MODEL_SIZE": "org/persian-ct2", "WHISPER_MODEL_REVISION": "a" * 40},
    )
    assert model == "org/persian-ct2"
    assert kwargs["revision"] == "a" * 40


def test_pinned_repositories_load_their_pinned_commit(monkeypatch):
    from sokhan.core import transcribe

    monkeypatch.setitem(transcribe.PINNED_MODEL_REVISIONS, "org/pinned-ct2", "b" * 40)
    monkeypatch.delenv("WHISPER_MODEL_REVISION", raising=False)
    _, kwargs = _loaded_with(monkeypatch, {"WHISPER_MODEL_SIZE": "org/pinned-ct2"})
    assert kwargs["revision"] == "b" * 40
    # An explicit WHISPER_MODEL_REVISION still wins over the built-in pin.
    _, kwargs = _loaded_with(
        monkeypatch,
        {"WHISPER_MODEL_SIZE": "org/pinned-ct2", "WHISPER_MODEL_REVISION": "v2"},
    )
    assert kwargs["revision"] == "v2"


def test_revision_of_the_configured_model_is_not_inherited_by_another(monkeypatch):
    model, kwargs = _loaded_with(
        monkeypatch,
        {"WHISPER_MODEL_SIZE": "org/persian-ct2", "WHISPER_MODEL_REVISION": "c" * 40},
        model_size="small",
    )
    assert model == "small"
    assert "revision" not in kwargs


def test_the_default_engine_is_pinned_by_commit(monkeypatch):
    from sokhan.config import Settings
    from sokhan.core import transcribe

    monkeypatch.delenv("WHISPER_MODEL_SIZE", raising=False)
    monkeypatch.delenv("WHISPER_MODEL_REVISION", raising=False)
    assert Settings(_env_file=None).whisper_model_size == transcribe.DEFAULT_ENGINE
    pinned = transcribe.PINNED_MODEL_REVISIONS[transcribe.DEFAULT_ENGINE]
    assert len(pinned) == 40 and all(char in "0123456789abcdef" for char in pinned)
    model, kwargs = _loaded_with(monkeypatch, {})
    assert model == transcribe.DEFAULT_ENGINE
    assert kwargs["revision"] == pinned
