"""The speed benchmark's recording and report, without running a model."""

import sys
import wave
from pathlib import Path

import numpy as np
import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

pytest.importorskip("faster_whisper")  # speed.py imports benchmark_wer

import speed  # noqa: E402


def _write_clip(path: Path, seconds: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(np.zeros(int(seconds * 16000), dtype="<i2").tobytes())


def test_recording_joins_clips_in_manifest_order_up_to_the_length(tmp_path):
    for name in ("a", "b", "c"):
        _write_clip(tmp_path / "clips" / f"{name}.wav", 30.0)
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "audio_file|reference\nclips/a.wav|یک\nclips/b.wav|دو\nclips/c.wav|سه\n", encoding="utf-8"
    )

    details = speed.build_recording(manifest, 1.0, tmp_path / "recording.wav")

    assert details["clips"] == 2
    assert details["seconds"] == 60.0
    with wave.open(str(tmp_path / "recording.wav"), "rb") as handle:
        assert handle.getnframes() == 60 * 16000


def test_a_manifest_shorter_than_asked_is_refused(tmp_path):
    _write_clip(tmp_path / "clips" / "a.wav", 5.0)
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("audio_file|reference\nclips/a.wav|یک\n", encoding="utf-8")

    with pytest.raises(SystemExit):
        speed.build_recording(manifest, 1.0, tmp_path / "recording.wav")


def _document(model, cpu_model):
    run = {
        "model": model,
        "load_seconds": 1.5,
        "seconds_per_audio_minute": 12.3,
        "cpu_seconds_per_audio_minute": 40.1,
        "rss_after_load_mb": 900.0,
        "peak_rss_mb": 1200.0,
    }
    provenance = {"cpu": {"model": cpu_model, "logical_cpus": 4}}
    recording = {"seconds": 600.0, "clips": 120}
    return {"recording": recording, "provenance": provenance, "runs": [run]}


def test_runs_from_one_machine_merge_into_one_table():
    merged = speed.merge_runs([_document("default", "EPYC"), _document("small", "EPYC")], "url")

    assert [run["model"] for run in merged["runs"]] == ["default", "small"]
    table = speed.markdown_table(merged)
    assert "| small | 1.5 | 12.3 | 40.1 | 900.0 | 1200.0 |" in table
    assert "10.0 min from 120 clips" in table


def test_runs_from_different_machines_are_refused():
    with pytest.raises(ValueError):
        speed.merge_runs([_document("default", "EPYC"), _document("small", "Xeon")])
