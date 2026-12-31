"""TinyASR as an engine: int4 Zipformer language packs through the library's C API.

TinyASR (https://github.com/dkaraush/tinyasr, Apache-2.0) is a Rust library
with a C API and no Python package. The API image builds it from a pinned
commit (backend/Dockerfile), and TINYASR_LIBRARY names the shared library.
Its language packs come from the TelegramMessenger/TinyASR repository on the
Hub at a pinned commit, like the Whisper weights, and are unzipped once into
DATA_DIR. Accuracy next to the Whisper engines: benchmarks/README.md.

A pack decodes only its own languages ("fa"; "en" and "fa"), and TinyASR
cuts each window at its own pauses with Silero VAD. Its segments carry no
confidence, so none of them is flagged for review.
"""

from __future__ import annotations

import ctypes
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
from sokhan.core.transcribe import Segment

logger = logging.getLogger(__name__)

HUB_REPO = "TelegramMessenger/TinyASR"
# The commit the packs are loaded at unless TINYASR_REVISION says otherwise.
PINNED_REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
VAD_FILE = "models/silero_vad.onnx.gz"
# The library's own default for a recorded file (DEFAULT_BEAM in src/lib.rs).
BEAM = 4
SAMPLE_RATE = 16_000
DECODING = "TinyASR file transcription (full-context pass), beam 4, its built-in Silero VAD, int4"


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


def fetch_model(pack: str, revision: str, directory: Path) -> tuple[Path, Path, dict[str, str]]:
    """Unzip a language pack and Silero VAD from the Hub into ``directory``.

    Files already unzipped there are kept. Returns both paths and the
    SHA-256 of each downloaded file.
    """
    from huggingface_hub import hf_hub_download

    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    digests = {}
    for name in (f"models/{pack}.tzf.gz", VAD_FILE):
        packed = Path(hf_hub_download(HUB_REPO, name, revision=revision))
        digests[name] = hashlib.sha256(packed.read_bytes()).hexdigest()
        target = directory / Path(name).with_suffix("").name
        if not target.exists():
            partial = target.with_name(target.name + ".partial")
            with gzip.open(packed, "rb") as source, partial.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            partial.replace(target)
        paths.append(target)
    return paths[0], paths[1], digests


class TinyAsr:
    """A loaded language pack, through the functions declared in include/tinyasr.h."""

    def __init__(self, library: Path, model: Path, vad: Path, threads: int = 1) -> None:
        lib = ctypes.CDLL(str(library))
        lib.tinyasr_version.restype = ctypes.c_uint32
        lib.tinyasr_load_file.restype = ctypes.c_void_p
        lib.tinyasr_load_file.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_lang_count.restype = ctypes.c_uint32
        lib.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
        lib.tinyasr_lang.restype = ctypes.c_char_p
        lib.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_new.restype = ctypes.c_void_p
        lib.tinyasr_file_new.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_file_push.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t,
        ]
        lib.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_next.restype = ctypes.c_char_p
        lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        self._lib = lib
        self.version = lib.tinyasr_version()
        error = ctypes.create_string_buffer(512)
        self._models = lib.tinyasr_load_file(
            str(model).encode(), str(vad).encode(), error, len(error)
        )
        if not self._models:
            raise RuntimeError(f"TinyASR could not load {model.name}: {error.value.decode()}")
        # Results are the same for any number of threads (tinyasr.h).
        lib.tinyasr_set_threads(self._models, threads)
        self.languages = [
            lib.tinyasr_lang(self._models, index).decode()
            for index in range(lib.tinyasr_lang_count(self._models))
        ]

    def pieces(self, samples: np.ndarray, language: str, beam: int = BEAM) -> list[list[dict]]:
        """The decoded pieces of 16 kHz mono float samples, each a list of words."""
        error = ctypes.create_string_buffer(512)
        handle = self._lib.tinyasr_file_new(
            self._models, language.encode(), beam, error, len(error)
        )
        if not handle:
            raise ValueError(f"TinyASR refused {language!r}: {error.value.decode()}")
        audio = np.ascontiguousarray(samples, dtype=np.float32)
        pieces = []
        try:
            self._lib.tinyasr_file_push(
                handle, audio.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), audio.size
            )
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


def choose_language(requested: str, languages: list[str]) -> str:
    """The pack language to decode in: Persian when the job leaves it to the engine."""
    if not requested or requested == "auto":
        return "fa" if "fa" in languages else languages[0]
    return requested


class TinyAsrTranscriber:
    """Chunk-local transcription with a TinyASR language pack."""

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
        self._engine: TinyAsr | None = None
        self._lock = threading.Lock()

    def _load(self) -> TinyAsr:
        with self._lock:
            if self._engine is None:
                if not self.library:
                    raise RuntimeError(
                        "ENGINE=tinyasr needs TINYASR_LIBRARY, the path of libtinyasr "
                        "(the API image ships it)"
                    )
                logger.info("loading TinyASR pack %s@%s", self.pack, self.revision)
                directory = Path(get_settings().data_dir) / "models" / "tinyasr" / self.revision
                model, vad, _ = fetch_model(self.pack, self.revision, directory)
                self._engine = TinyAsr(Path(self.library), model, vad, self.threads)
        return self._engine

    def transcribe(self, samples: np.ndarray, sample_rate: int, language: str) -> list[Segment]:
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"TinyASR decodes {SAMPLE_RATE} Hz audio, not {sample_rate} Hz")
        engine = self._load()
        return pieces_to_segments(
            engine.pieces(samples, choose_language(language, engine.languages))
        )
