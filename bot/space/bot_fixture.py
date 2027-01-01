"""Decode the fixed short recordings in one allocation, without joining their audio."""

from __future__ import annotations

import hashlib
import platform
import tempfile
from dataclasses import asdict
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


VARIANTS = ("wav", "opus", "hiss", "band")
BIT_RATE = 24000
SNR_DB = 10
BAND_HZ = (300, 3400)


def _opus(samples, target: Path, rate: int) -> None:
    import av
    import numpy as np

    pcm = np.rint(np.clip(samples, -1, 32767 / 32768) * 32768).astype("int16")
    with av.open(str(target), mode="w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=rate)
        stream.codec_context.layout = "mono"
        stream.codec_context.format = "s16"
        stream.bit_rate = BIT_RATE
        stream.codec_context.options = {"application": "voip", "vbr": "on"}
        frame = av.AudioFrame.from_ndarray(pcm[None, :], format="s16", layout="mono")
        frame.sample_rate = rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)


def _window(path: Path):
    import transcription

    chunks, starts, _ = transcription.cut_windows(path, max_seconds=30)
    if len(chunks) != 1 or starts != [0.0]:
        raise ValueError(f"expected one short window for {path.name}")
    return chunks[0]


def voice_windows(samples, digest: str, target: Path):
    """Independent distortions before the same codec, not a Telegram round trip."""
    import numpy as np
    from transcription import SAMPLE_RATE

    signal = samples.astype(np.float64)
    rng = np.random.Generator(np.random.PCG64(int(digest[:16], 16)))
    noise = rng.standard_normal(len(signal))
    noise *= np.linalg.norm(signal) / (np.linalg.norm(noise) * 10 ** (SNR_DB / 20))
    frequencies = np.fft.rfftfreq(len(signal), 1 / SAMPLE_RATE)
    spectrum = np.fft.rfft(signal)
    spectrum[(frequencies < BAND_HZ[0]) | (frequencies > BAND_HZ[1])] = 0
    limited = np.fft.irfft(spectrum, n=len(signal))
    for source in (signal, signal + noise, limited):
        _opus(source / max(1.0, float(np.max(np.abs(source)))), target, SAMPLE_RATE)
        decoded = _window(target)
        if abs(len(decoded) - len(samples)) > SAMPLE_RATE // 50:
            raise ValueError("unexpected change in duration through Opus")
        yield decoded


def measure(directory: Path, expected: str, decode, compute_type: str, *, voice=False) -> dict:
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
    variants = VARIANTS if voice else ("wav",)
    windows = []
    labels = []
    with tempfile.TemporaryDirectory() as work:
        for name, digest in files.items():
            clean = _window(directory / name)
            windows.append(clean)
            if voice:
                windows.extend(voice_windows(clean, digest, Path(work) / "voice.ogg"))
            labels.extend((name, variant) for variant in variants)

    decoded, device = decode(windows, "fa")
    clips = []
    for (name, variant), samples, found in zip(labels, windows, decoded, strict=True):
        duration = len(samples) / transcription.SAMPLE_RATE
        segments = transcription.finish([found], [0.0], duration)
        clip = {
            "audio": f"clips/{name}",
            "sha256": files[name],
            "pcm_sha256": hashlib.sha256(samples.tobytes()).hexdigest(),
            "raw_hypothesis": " ".join(segment.text for segment in segments).strip(),
        }
        if voice:
            clip.update(variant=variant, lines=[asdict(line) for line in segments])
        clips.append(clip)
    result = {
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
    if voice:
        import av

        result["voice"] = {
            "codec": "libopus",
            "container": "ogg",
            "application": "voip",
            "vbr": True,
            "bit_rate": BIT_RATE,
            "input_hz": transcription.SAMPLE_RATE,
            "snr_db": SNR_DB,
            "band_hz": list(BAND_HZ),
            "review_below": settings.low_confidence_threshold,
            "libraries": av.library_versions,
        }
    return result
