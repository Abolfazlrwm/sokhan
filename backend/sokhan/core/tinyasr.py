"""TinyASR, the default engine: int4 Zipformer language packs through its C API.

TinyASR (https://github.com/dkaraush/tinyasr, Apache-2.0) is a Rust library
with a C API and no Python package. The API image builds it from a pinned
commit (backend/scripts/build_tinyasr.sh), and TINYASR_LIBRARY names the
shared library. The language packs, Silero VAD and tinylid come from the
TelegramMessenger/TinyASR repository on the Hub at a pinned commit, are
checked against the SHA-256 the Hub lists for them and are unzipped once
into DATA_DIR. Accuracy and speed next to the Whisper engines:
benchmarks/README.md.

Persian is decoded with TINYASR_PACK ("fa" unless set) and English with the
"en-fa" pack, loaded with the first English window. A job in "auto" is
decoded in whichever of the two tinylid hears in the window. TinyASR cuts
each window again at its own pauses with Silero VAD. Its segments carry no
confidence, so none of them is flagged for review.
"""

from __future__ import annotations

import ctypes
import functools
import gzip
import hashlib
import json
import logging
import os
import shutil
import threading
from pathlib import Path

import numpy as np

from sokhan.config import get_settings
from sokhan.core.transcribe import TINYASR_LANGUAGES, Segment

logger = logging.getLogger(__name__)

HUB_REPO = "TelegramMessenger/TinyASR"
# The commit the files are loaded at unless TINYASR_REVISION says otherwise.
PINNED_REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
# What the Hub lists for those files at PINNED_REVISION; a download that does
# not match is refused.
PINNED_SHA256 = {
    "models/fa.tzf.gz": "88dce8f9af55e337f325834222808017fe5764a35e5a8ac52375b4779808e71f",
    "models/en-fa.tzf.gz": "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411",
    "models/silero_vad.onnx.gz": "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
    "models/tinylid.bin.gz": "40237963d6012b31ac8a62a3efe887f0a1a1a07ed6dd99bf0b3e48b739029876",
}
VAD_FILE = "models/silero_vad.onnx.gz"
LID_FILE = "models/tinylid.bin.gz"
# English comes from the pack that has it next to Persian.
ENGLISH_PACK = "en-fa"
# The library's own default for a recorded file (DEFAULT_BEAM in src/lib.rs).
BEAM = 4
SAMPLE_RATE = 16_000
DECODING = "TinyASR file transcription (full-context pass), beam 4, its built-in Silero VAD, int4"


class UnsupportedLanguage(ValueError):
    """A language none of the packs Sokhan uses decodes."""


def parse_spec(spec: str) -> tuple[str, str]:
    """``"tinyasr:fa@<commit>"`` -> ``("fa", "<commit>")``: a language pack at a Hub commit."""
    pack, separator, revision = spec.removeprefix("tinyasr:").partition("@")
    if not spec.startswith("tinyasr:") or not pack or not separator or not revision:
        raise ValueError(f"invalid TinyASR spec {spec!r}: expected tinyasr:PACK@COMMIT")
    return pack, revision


def join_words(words: list[dict]) -> str:
    """Words as text: separated by spaces, except those marked ``join``."""
    text = ""
    for word in words:
        text += word["text"] if word.get("join") else " " + word["text"]
    return text.strip()


def pieces_to_segments(pieces: list[list[dict]]) -> list[Segment]:
    """One segment per decoded piece (a sentence, cut at a pause), in window time."""
    segments = []
    for piece in pieces:
        text = join_words(piece)
        if text:
            segments.append(
                Segment(start=float(piece[0]["start"]), end=float(piece[-1]["end"]), text=text)
            )
    return segments


def fetch_file(name: str, revision: str, directory: Path) -> tuple[Path, str]:
    """A file of the Hub repository, unzipped into ``directory``, and its SHA-256.

    At PINNED_REVISION a download whose SHA-256 differs from PINNED_SHA256 is
    refused. A file already unzipped in ``directory`` is kept.
    """
    from huggingface_hub import hf_hub_download

    packed = Path(hf_hub_download(HUB_REPO, name, revision=revision))
    digest = hashlib.sha256(packed.read_bytes()).hexdigest()
    expected = PINNED_SHA256.get(name) if revision == PINNED_REVISION else None
    if expected and digest != expected:
        raise RuntimeError(f"{name} at {revision[:7]} has SHA-256 {digest}, expected {expected}")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / Path(name).with_suffix("").name
    if not target.exists():
        partial = target.with_name(target.name + ".partial")
        with gzip.open(packed, "rb") as source, partial.open("wb") as sink:
            shutil.copyfileobj(source, sink)
        partial.replace(target)
    return target, digest


def fetch_model(pack: str, revision: str, directory: Path) -> tuple[Path, Path, dict[str, str]]:
    """A language pack and Silero VAD, unzipped into ``directory``, with their SHA-256."""
    name = f"models/{pack}.tzf.gz"
    model, model_digest = fetch_file(name, revision, directory)
    vad, vad_digest = fetch_file(VAD_FILE, revision, directory)
    return model, vad, {name: model_digest, VAD_FILE: vad_digest}


@functools.cache
def load_library(path: str) -> ctypes.CDLL:
    """The shared library, with the types of the functions used here (tinyasr.h, tinylid.h)."""
    lib = ctypes.CDLL(path)
    pointer, size, text = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p
    floats = ctypes.POINTER(ctypes.c_float)
    signatures = {
        "tinyasr_version": ([], ctypes.c_uint32),
        "tinyasr_load_file": ([text, text, text, size], pointer),
        "tinyasr_set_threads": ([pointer, ctypes.c_uint32], None),
        "tinyasr_lang_count": ([pointer], ctypes.c_uint32),
        "tinyasr_lang": ([pointer, ctypes.c_uint32], text),
        "tinyasr_free": ([pointer], None),
        "tinyasr_file_new": ([pointer, text, ctypes.c_uint32, text, size], pointer),
        "tinyasr_file_push": ([pointer, floats, size], None),
        "tinyasr_file_finish": ([pointer], None),
        "tinyasr_file_next": ([pointer], text),
        "tinyasr_file_free": ([pointer], None),
        "tinylid_load": ([text, size], pointer),
        "tinylid_set_vad": ([pointer, text, size], ctypes.c_int32),
        "tinylid_set_threads": ([pointer, ctypes.c_uint32], None),
        "tinylid_detect": ([pointer, floats, size, text, text, size, floats], ctypes.c_int32),
    }
    for name, (argtypes, restype) in signatures.items():
        function = getattr(lib, name)
        function.argtypes = argtypes
        function.restype = restype
    return lib


def _floats(samples: np.ndarray) -> tuple[np.ndarray, object]:
    """Samples as contiguous float32 and a pointer to them; keep the array while it is used."""
    audio = np.ascontiguousarray(samples, dtype=np.float32)
    return audio, audio.ctypes.data_as(ctypes.POINTER(ctypes.c_float))


class TinyAsr:
    """A loaded language pack."""

    def __init__(self, library: Path, model: Path, vad: Path, threads: int = 1) -> None:
        self._lib = load_library(str(library))
        self.version = self._lib.tinyasr_version()
        error = ctypes.create_string_buffer(512)
        self._models = self._lib.tinyasr_load_file(
            str(model).encode(), str(vad).encode(), error, len(error)
        )
        if not self._models:
            raise RuntimeError(f"TinyASR could not load {model.name}: {error.value.decode()}")
        # Results are the same for any number of threads (tinyasr.h).
        self._lib.tinyasr_set_threads(self._models, threads)
        self.languages = [
            self._lib.tinyasr_lang(self._models, index).decode()
            for index in range(self._lib.tinyasr_lang_count(self._models))
        ]

    def pieces(self, samples: np.ndarray, language: str, beam: int = BEAM) -> list[list[dict]]:
        """The decoded pieces of 16 kHz mono float samples, each a list of words."""
        error = ctypes.create_string_buffer(512)
        handle = self._lib.tinyasr_file_new(
            self._models, language.encode(), beam, error, len(error)
        )
        if not handle:
            raise UnsupportedLanguage(f"TinyASR refused {language!r}: {error.value.decode()}")
        audio, data = _floats(samples)
        pieces = []
        try:
            self._lib.tinyasr_file_push(handle, data, audio.size)
            self._lib.tinyasr_file_finish(handle)
            while (piece := self._lib.tinyasr_file_next(handle)) is not None:
                pieces.append(json.loads(piece.decode("utf-8")))
        finally:
            self._lib.tinyasr_file_free(handle)
        return pieces

    def transcribe(self, samples: np.ndarray, language: str, beam: int = BEAM) -> str:
        return join_words(
            [word for piece in self.pieces(samples, language, beam) for word in piece]
        )

    def close(self) -> None:
        self._lib.tinyasr_free(self._models)
        self._models = None


class Tinylid:
    """Spoken language identification, on the speech Silero VAD finds (tinylid.h)."""

    def __init__(self, library: Path, model: Path, vad: Path, threads: int = 1) -> None:
        self._lib = load_library(str(library))
        data = model.read_bytes()
        self._model = self._lib.tinylid_load(data, len(data))
        if not self._model:
            raise RuntimeError(f"tinylid could not load {model.name}")
        vad_data = vad.read_bytes()
        if self._lib.tinylid_set_vad(self._model, vad_data, len(vad_data)) != 0:
            raise RuntimeError(f"tinylid could not load {vad.name}")
        self._lib.tinylid_set_threads(self._model, threads)

    def detect(self, samples: np.ndarray, candidates: tuple[str, ...]) -> str | None:
        """Which candidate is spoken in 16 kHz mono samples; None when there is no speech."""
        audio, data = _floats(samples)
        language = ctypes.create_string_buffer(32)
        found = self._lib.tinylid_detect(
            self._model,
            data,
            audio.size,
            ",".join(candidates).encode(),
            language,
            len(language),
            None,
        )
        return language.value.decode() if found == 1 else None


class TinyAsrTranscriber:
    """Chunk-local transcription with TinyASR, in Persian, English or what tinylid hears."""

    def __init__(
        self,
        pack: str | None = None,
        revision: str | None = None,
        library: str | None = None,
        threads: int | None = None,
    ) -> None:
        settings = get_settings()
        self.pack = pack or settings.tinyasr_pack
        self.revision = revision or settings.tinyasr_revision or PINNED_REVISION
        self.library = library or settings.tinyasr_library
        self.threads = threads or settings.tinyasr_threads or os.cpu_count() or 1
        self._packs: dict[str, TinyAsr] = {}
        self._lid: Tinylid | None = None
        self._lock = threading.Lock()

    def _library(self) -> Path:
        if not self.library:
            raise RuntimeError(
                "ENGINE=tinyasr needs TINYASR_LIBRARY, the path of libtinyasr built by "
                "backend/scripts/build_tinyasr.sh (the API image ships it); "
                "ENGINE=whisper needs no library"
            )
        return Path(self.library)

    def _directory(self) -> Path:
        return Path(get_settings().data_dir) / "models" / "tinyasr" / self.revision

    def _load(self, pack: str | None = None) -> TinyAsr:
        """The pack, loaded once; TINYASR_PACK unless another is named."""
        pack = pack or self.pack
        with self._lock:
            if pack not in self._packs:
                library = self._library()
                logger.info("loading TinyASR pack %s@%s", pack, self.revision)
                model, vad, _ = fetch_model(pack, self.revision, self._directory())
                self._packs[pack] = TinyAsr(library, model, vad, self.threads)
            return self._packs[pack]

    def _tinylid(self) -> Tinylid:
        with self._lock:
            if self._lid is None:
                library = self._library()
                lid, _ = fetch_file(LID_FILE, self.revision, self._directory())
                vad, _ = fetch_file(VAD_FILE, self.revision, self._directory())
                self._lid = Tinylid(library, lid, vad, self.threads)
            return self._lid

    def pack_for(self, language: str) -> str:
        """The pack for ``language``: TINYASR_PACK if it has it, else en-fa for English."""
        if language in self.pack.split("-"):
            return self.pack
        if language == "en":
            return ENGLISH_PACK
        raise UnsupportedLanguage(
            f"the TinyASR engine decodes {' and '.join(TINYASR_LANGUAGES)}, not {language!r}; "
            "ENGINE=whisper decodes the others"
        )

    def language_of(self, samples: np.ndarray, requested: str) -> str:
        """The language to decode a window in: for "auto", what tinylid hears, else Persian."""
        if requested and requested != "auto":
            return requested
        return self._tinylid().detect(samples, TINYASR_LANGUAGES) or "fa"

    def transcribe(self, samples: np.ndarray, sample_rate: int, language: str) -> list[Segment]:
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"TinyASR decodes {SAMPLE_RATE} Hz audio, not {sample_rate} Hz")
        language = self.language_of(samples, language)
        engine = self._load(self.pack_for(language))
        return pieces_to_segments(engine.pieces(samples, language))
