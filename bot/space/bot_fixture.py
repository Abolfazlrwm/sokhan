"""Decode the fixed short recordings in one allocation, without joining their audio."""

from __future__ import annotations

import hashlib
import platform
from importlib.metadata import version
from pathlib import Path


def recordings(directory: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.glob("cv_fa_*.wav"))
    }


def fingerprint(files: dict[str, str]) -> str:
    rows = "".join(f"{name}:{files[name]}\n" for name in sorted(files))
    return hashlib.sha256(rows.encode()).hexdigest()


def measure(directory: Path, expected: str, decode, compute_type: str) -> dict:
    # The scoring runner also imports the fingerprint code, without the engine installed.
    import transcription
    from sokhan.config import get_settings
    from sokhan.core.transcribe import DEFAULT_ENGINE, PINNED_MODEL_REVISIONS

    files = recordings(directory)
    if len(files) != 37 or fingerprint(files) != expected:
        raise ValueError("fixture differs from the 37 recordings in the checkout")
    settings = get_settings()
    if settings.whisper_initial_prompt or settings.whisper_hotwords:
        raise ValueError("the fixture runs without prompts or hotwords")
    windows = []
    for name in files:
        chunks, starts, _ = transcription.cut_windows(directory / name, max_seconds=30)
        if len(chunks) != 1 or starts != [0.0]:
            raise ValueError(f"expected one short window for {name}")
        windows.append(chunks[0])

    decoded, device = decode(windows, "fa")
    clips = []
    for name, samples, found in zip(files, windows, decoded, strict=True):
        duration = len(samples) / transcription.SAMPLE_RATE
        segments = transcription.finish([found], [0.0], duration)
        clips.append(
            {
                "audio": f"clips/{name}",
                "sha256": files[name],
                "pcm_sha256": hashlib.sha256(samples.tobytes()).hexdigest(),
                "raw_hypothesis": " ".join(segment.text for segment in segments).strip(),
            }
        )
    return {
        "model": DEFAULT_ENGINE,
        "revision": PINNED_MODEL_REVISIONS[DEFAULT_ENGINE],
        "device": device,
        "compute_type": compute_type,
        "settings": {
            "language": "fa",
            "beam_size": settings.whisper_beam_size,
            "vad": settings.whisper_vad_filter,
            "word_timestamps": settings.whisper_word_confidence,
            "punctuation": settings.punctuation_enabled,
            "polish": settings.fa_polish,
        },
        "python": platform.python_version(),
        "versions": {pkg: version(pkg) for pkg in ("av", "numpy", "faster-whisper", "ctranslate2")},
        "per_clip": clips,
    }
