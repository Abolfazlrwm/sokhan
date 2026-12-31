"""TinyASR's int4 Zipformer models through the library's C API, for the benchmarks.

TinyASR (https://github.com/dkaraush/tinyasr, Apache-2.0) has no Python
package of its own. The held-out workflow builds its shared library from a
pinned commit, and this module calls the functions declared in its
include/tinyasr.h with ctypes. The models come from the
TelegramMessenger/TinyASR repository on the Hub, pinned to a commit like the
Whisper weights.
"""

from __future__ import annotations

import ctypes
import gzip
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np

HUB_REPO = "TelegramMessenger/TinyASR"
VAD_FILE = "models/silero_vad.onnx.gz"
# The library's own default for a recorded file (DEFAULT_BEAM in src/lib.rs).
BEAM = 4
DECODING = "TinyASR file transcription (full-context pass), beam 4, its built-in Silero VAD, int4"


def parse_spec(spec: str) -> tuple[str, str]:
    """``"tinyasr:fa@<commit>"`` -> ``("fa", "<commit>")``: a language pack at a Hub commit."""
    pack, separator, revision = spec.removeprefix("tinyasr:").partition("@")
    if not spec.startswith("tinyasr:") or not pack or not separator or not revision:
        raise ValueError(f"invalid TinyASR spec {spec!r}: expected tinyasr:PACK@COMMIT")
    return pack, revision


def join_words(pieces: list[list[dict]]) -> str:
    """The text of decoded pieces: words joined by spaces, except those marked ``join``."""
    text = ""
    for piece in pieces:
        for word in piece:
            text += word["text"] if word.get("join") else " " + word["text"]
    return text.strip()


def fetch_model(pack: str, revision: str, directory: Path) -> tuple[Path, Path, dict[str, str]]:
    """Unzip a language pack and Silero VAD from the Hub into ``directory``.

    Returns both paths and the SHA-256 of each downloaded file.
    """
    from huggingface_hub import hf_hub_download

    paths = []
    digests = {}
    for name in (f"models/{pack}.tzf.gz", VAD_FILE):
        packed = Path(hf_hub_download(HUB_REPO, name, revision=revision))
        target = directory / Path(name).with_suffix("").name
        with gzip.open(packed, "rb") as source, target.open("wb") as sink:
            shutil.copyfileobj(source, sink)
        digests[name] = hashlib.sha256(packed.read_bytes()).hexdigest()
        paths.append(target)
    return paths[0], paths[1], digests


class TinyAsr:
    """A loaded language pack; ``transcribe`` takes 16 kHz mono float samples."""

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

    def transcribe(self, samples: np.ndarray, language: str, beam: int = BEAM) -> str:
        error = ctypes.create_string_buffer(512)
        handle = self._lib.tinyasr_file_new(
            self._models, language.encode(), beam, error, len(error)
        )
        if not handle:
            raise RuntimeError(f"TinyASR refused {language!r}: {error.value.decode()}")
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
        return join_words(pieces)

    def close(self) -> None:
        self._lib.tinyasr_free(self._models)
        self._models = None
