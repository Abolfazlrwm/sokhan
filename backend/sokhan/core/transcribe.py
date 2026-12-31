"""Transcription engines.

`FasterWhisperTranscriber` wraps faster-whisper with a lazily-loaded
process-wide singleton model (the weights are heavy; load them once).
`FakeTranscriber` produces deterministic segments so tests and CI can
exercise the whole pipeline without downloading model weights.

The engine also carries a language-drift guard: Whisper sometimes ignores
a forced language on short or noise-heavy clips and decodes text in an
unrelated language (Icelandic was observed on a forced-fa fixture clip).
When a forced-language decode comes back mostly outside the language's
script, the engine retries once deterministically (temperature 0) with the
VAD filter forced on — measured on the drift clip: WER 100% -> 40% — and
keeps whichever result better matches the target script.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from sokhan.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Unicode blocks per language code, used by the drift guard. A decode whose
# letters mostly fall outside the language's script is presumed to have
# drifted and is retried once. Languages without an entry are never guarded.
_LANGUAGE_SCRIPT_BLOCKS: dict[str, tuple[tuple[int, int], ...]] = {
    "fa": ((0x0600, 0x06FF),),
    "ar": ((0x0600, 0x06FF),),
    "ur": ((0x0600, 0x06FF),),
    "ps": ((0x0600, 0x06FF),),
}

# Below this share of target-script letters a decode is judged drifted.
# Non-zero: Persian text still contains the occasional Latin brand name.
_DRIFT_SCRIPT_THRESHOLD = 0.5

# Decoding fewer letters than this is too weak evidence to retry on.
_MIN_LETTERS_FOR_DRIFT = 8


def script_ratio(text: str, blocks: tuple[tuple[int, int], ...]) -> float:
    """Share of alphabetic characters that fall inside the given blocks."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 1.0
    inside = sum(1 for c in letters if any(low <= ord(c) <= high for low, high in blocks))
    return inside / len(letters)


def looks_like_wrong_language(text: str, language: str) -> bool:
    """Whether a forced-language decode drifted to another script.

    Requires enough letters to judge (short answers like "OK" must not
    trigger a retry) and only ever fires for languages listed in
    `_LANGUAGE_SCRIPT_BLOCKS`.
    """
    blocks = _LANGUAGE_SCRIPT_BLOCKS.get(language)
    if blocks is None:
        return False
    letters = [c for c in text if c.isalpha()]
    if len(letters) < _MIN_LETTERS_FOR_DRIFT:
        return False
    return script_ratio(text, blocks) < _DRIFT_SCRIPT_THRESHOLD


@dataclass
class Segment:
    """One transcript span with chunk-local timestamps (seconds).

    `confidence` in (0, 1] is the mean probability the model gave the
    span's words, or exp(avg_logprob) when it reported no words (a value
    faster-whisper shares across every span of a 30-second window).
    `None` when the engine does not produce one.
    """

    start: float
    end: float
    text: str
    avg_logprob: float = 0.0
    confidence: float | None = None
    speaker: str | None = None


# Called with the fraction (0..1) of the current chunk decoded so far.
ProgressCallback = Callable[[float], None]

# The model ENGINE=whisper loads unless WHISPER_MODEL_SIZE names another:
# givia/whisper-large-v3-turbo-persian (v5, CC-BY-4.0) converted to
# CTranslate2 int8 by training/convert_ct2.py in the "Publish engine"
# workflow; conversion.json in the repository lists the source commit and
# every file's SHA-256 (ADR 0009, benchmarks/README.md).
DEFAULT_ENGINE = "Abol0pati/whisper-large-v3-turbo-persian-ct2"

# Hub commits that recommended engines are pinned to, so a push to their
# repository cannot change what a deployment serves.
# WHISPER_MODEL_REVISION overrides; unlisted repositories load main.
PINNED_MODEL_REVISIONS: dict[str, str] = {
    DEFAULT_ENGINE: "88ba02d39520c5aa3c4bf1c1b179dd1b5ab91afe",
}


def model_revision(model_size: str, configured: str = "") -> str | None:
    """The Hub revision to load `model_size` at; None means its main branch."""
    return configured or PINNED_MODEL_REVISIONS.get(model_size)


class Transcriber(Protocol):
    def transcribe(self, samples: np.ndarray, sample_rate: int, language: str) -> list[Segment]: ...


def reports_progress(engine: object) -> bool:
    """Whether `engine.transcribe` accepts an `on_progress` callback.

    Opt-in via a class attribute, so third-party engines and test doubles
    with the plain three-argument signature keep working unchanged.
    """
    return bool(getattr(engine, "reports_progress", False))


class FasterWhisperTranscriber:
    """Chunk-local transcription with faster-whisper."""

    reports_progress = True

    def __init__(
        self,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        revision: str | None = None,
    ) -> None:
        settings = get_settings()
        self.model_size = model_size or settings.whisper_model_size
        self.device = device or settings.whisper_device
        self.compute_type = compute_type or settings.whisper_compute_type
        if revision is None:
            # WHISPER_MODEL_REVISION belongs to WHISPER_MODEL_SIZE: an engine
            # built for another model must not inherit its commit.
            configured = (
                settings.whisper_model_revision
                if self.model_size == settings.whisper_model_size
                else ""
            )
            revision = model_revision(self.model_size, configured)
        self.revision = revision or None
        self._model = None

    def _load(self):  # type: ignore[no-untyped-def]
        if self._model is None:
            from faster_whisper import WhisperModel

            logger.info(
                "loading whisper model %s@%s (%s/%s)",
                self.model_size,
                self.revision or "main",
                self.device,
                self.compute_type,
            )
            options: dict[str, object] = {"device": self.device, "compute_type": self.compute_type}
            if self.revision:
                options["revision"] = self.revision
            self._model = WhisperModel(self.model_size, **options)
        return self._model

    def transcribe(
        self,
        samples: np.ndarray,
        sample_rate: int,
        language: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Segment]:
        model = self._load()
        settings = get_settings()
        options: dict[str, object] = {
            "vad_filter": settings.whisper_vad_filter,
            "beam_size": settings.whisper_beam_size,
        }
        if settings.whisper_initial_prompt:
            options["initial_prompt"] = settings.whisper_initial_prompt
        if settings.whisper_hotwords:
            # faster-whisper's hotword biasing: names, brands and jargon the
            # acoustic model keeps mangling, passed through to the decoder.
            options["hotwords"] = settings.whisper_hotwords
        if language and language != "auto":
            options["language"] = language
        if settings.whisper_word_confidence:
            # Word probabilities give every segment its own confidence.
            options["word_timestamps"] = True
        chunk_seconds = len(samples) / sample_rate
        segments = self._collect(model.transcribe(samples, **options), on_progress, chunk_seconds)
        if (
            language
            and language != "auto"
            and looks_like_wrong_language(" ".join(s.text for s in segments), language)
        ):
            # Deterministic retry with the VAD filter forced on: the drift
            # clip's noise floor was what pulled the decoder off-language.
            logger.warning(
                "decode drifted away from %s; retrying deterministically with VAD",
                language,
            )
            retry_options = {
                **options,
                "temperature": 0.0,
                "condition_on_previous_text": False,
                "vad_filter": True,
            }
            retry_segments = self._collect(model.transcribe(samples, **retry_options))
            blocks = _LANGUAGE_SCRIPT_BLOCKS[language]
            first_ratio = script_ratio(" ".join(s.text for s in segments), blocks)
            retry_ratio = script_ratio(" ".join(s.text for s in retry_segments), blocks)
            if retry_ratio > first_ratio:
                segments = retry_segments
        return segments

    def _collect(
        self,
        result,
        on_progress: ProgressCallback | None = None,
        chunk_seconds: float = 0.0,
    ) -> list[Segment]:
        """Materialize the lazy segment iterator into Segment records."""
        segments: list[Segment] = []
        # faster-whisper decodes lazily, segment by segment, so each step of
        # this loop is real work done: report how far into the chunk it is.
        for segment in result[0]:
            if on_progress is not None and chunk_seconds > 0:
                on_progress(min(1.0, float(segment.end) / chunk_seconds))
            text = segment.text.strip()
            if not text:
                continue
            avg_logprob = float(segment.avg_logprob)
            segments.append(
                Segment(
                    start=float(segment.start),
                    end=float(segment.end),
                    text=text,
                    avg_logprob=avg_logprob,
                    confidence=segment_confidence(getattr(segment, "words", None), avg_logprob),
                )
            )
        return segments


def segment_confidence(words: Sequence[object] | None, avg_logprob: float) -> float:
    """The mean probability of a segment's words; exp(avg_logprob) without words.

    faster-whisper reports avg_logprob per 30-second window and copies it to
    every segment the window yields, so on its own it cannot single out the
    line that needs checking. Word probabilities can: on the 14 fixture
    clips held out from the default engine's training data their mean
    ranks clips by word error rate at Spearman -0.77, against -0.42 for the
    window value (benchmarks/confidence.py, benchmarks/README.md).
    """
    probabilities = [float(getattr(word, "probability", 0.0)) for word in words or ()]
    if probabilities:
        return sum(probabilities) / len(probabilities)
    return math.exp(avg_logprob)


class FakeTranscriber:
    """Deterministic engine for tests: one or two fixed Persian segments."""

    reports_progress = True

    def transcribe(
        self,
        samples: np.ndarray,
        sample_rate: int,
        language: str,
        on_progress: ProgressCallback | None = None,
    ) -> list[Segment]:
        duration = len(samples) / sample_rate
        segments: list[Segment] = []
        if duration >= 1.0:
            segments.append(
                Segment(
                    start=0.0,
                    end=min(2.0, duration / 2),
                    text="سلام بر تو",
                    avg_logprob=-0.2,
                    confidence=0.962,
                )
            )
        if duration >= 3.0:
            segments.append(
                Segment(
                    start=min(2.5, duration - 1.0),
                    end=duration,
                    text="حالت چطور است",
                    avg_logprob=-0.3,
                    confidence=0.931,
                )
            )
        if on_progress is not None and duration > 0:
            for segment in segments:
                on_progress(min(1.0, segment.end / duration))
        return segments


_transcriber: Transcriber | None = None


# The languages ENGINE=tinyasr decodes (sokhan/core/tinyasr.py); a job may
# also ask for "auto".
TINYASR_LANGUAGES = ("fa", "en")


def engine_name(settings: Settings) -> str:
    """What a deployment transcribes with: the Whisper model, or ``tinyasr:<pack>``."""
    if settings.engine == "tinyasr":
        return f"tinyasr:{settings.tinyasr_pack}"
    return settings.whisper_model_size


def engine_languages(settings: Settings) -> frozenset[str] | None:
    """The job languages the configured engine decodes, "auto" included; None for Whisper's all."""
    if settings.engine == "tinyasr":
        return frozenset({*TINYASR_LANGUAGES, "auto"})
    return None


def get_transcriber() -> Transcriber:
    """Process-wide singleton; the model is heavy and loaded once."""
    global _transcriber
    if _transcriber is None:
        if get_settings().engine == "tinyasr":
            from sokhan.core.tinyasr import TinyAsrTranscriber

            _transcriber = TinyAsrTranscriber()
        else:
            _transcriber = FasterWhisperTranscriber()
    return _transcriber


def set_transcriber(transcriber: Transcriber | None) -> None:
    """Swap the singleton; used by tests to inject the fake engine."""
    global _transcriber
    _transcriber = transcriber
