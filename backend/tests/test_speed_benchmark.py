"""The speed benchmark's recording and report, without running a model."""

import json
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import pack_lab  # noqa: E402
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
    assert details["frames"] == 60 * 16000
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


def test_merge_rejects_another_attempt_on_the_same_cpu():
    first, second = _document("a", "EPYC"), _document("b", "EPYC")
    first["provenance"]["run_attempt"] = "1"
    second["provenance"]["run_attempt"] = "2"
    with pytest.raises(ValueError, match="provenance"):
        speed.merge_runs([first, second])


def test_pack_speed_uses_raw_median_and_requires_the_same_weights_and_threads():
    session = json.loads(pack_lab.SESSION.read_text(encoding="utf-8"))
    documents = []
    for pack in pack_lab.PACKS:
        source = pack_lab.select(session, pack)
        doc = _document(source["model"], "test")
        doc["provenance"].update(run_id="test", run_attempt="1", job="measure")
        doc["recording"] = {"frames": 16000 * 120, "sha256": "test"}
        doc["runs"][0].update(
            model_revision=pack_lab.REVISION,
            language="fa",
            beam_size=4,
            threads=2,
            files_sha256=source["tinyasr"]["files_sha256"].copy(),
            library_commit=source["tinyasr"]["library_commit"],
            gzip_bytes={f"models/{pack}.tzf.gz": 100, pack_lab.VAD: 10},
            peak_rss_kib=1024,
            passes=[{"wall_ns": ns} for ns in (9_000_000_000, 1, 3_000_000_001)],
        )
        documents.append(doc)
    merged = speed.merge_runs(documents, "test")
    result = pack_lab.resources(session, merged)
    assert result["fa"]["seconds_per_audio_minute"] == "3000000001/2000000000"
    assert result["en-fa"]["pack_gzip_bytes"] == 100
    run = merged["runs"][1]
    run["threads"] = 1
    with pytest.raises(ValueError, match="incompatible speed"):
        pack_lab.resources(session, merged)
    run["threads"] = 2
    run["files_sha256"][pack_lab.VAD] = "other"
    with pytest.raises(ValueError, match="incompatible speed"):
        pack_lab.resources(session, merged)
