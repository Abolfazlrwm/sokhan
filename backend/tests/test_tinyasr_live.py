"""TinyASR with its real library and Persian pack, run by the tinyasr CI job."""

import csv
import os
from pathlib import Path

import pytest
from sokhan.config import get_settings
from sokhan.core.tinyasr import TinyAsrTranscriber
from sokhan.core.transcribe import script_ratio

pytestmark = [
    pytest.mark.tinyasr,
    pytest.mark.skipif(not os.environ.get("TINYASR_LIBRARY"), reason="TINYASR_LIBRARY is not set"),
]

FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks" / "data"
PERSIAN = ((0x0600, 0x06FF),)


def test_fixture_clips_come_back_as_persian_segments_inside_each_clip(monkeypatch, tmp_path):
    from faster_whisper.audio import decode_audio

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    with (FIXTURE / "manifest.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="|"))[:5]
    transcriber = TinyAsrTranscriber()

    for row in rows:
        samples = decode_audio(str(FIXTURE / row["audio_file"]))
        duration = len(samples) / 16000
        segments = transcriber.transcribe(samples, 16000, "fa")
        text = " ".join(segment.text for segment in segments)
        # An annotation on the job, so the run page shows what came back.
        print(f"::notice title=TinyASR fa::{row['audio_file']}: {text}")

        assert segments, row["audio_file"]
        assert all(0 <= s.start <= s.end <= duration + 0.1 for s in segments)
        assert script_ratio(text, PERSIAN) > 0.9
    get_settings.cache_clear()


def test_tinylid_hears_persian_in_the_fixture_clips(monkeypatch, tmp_path):
    from faster_whisper.audio import decode_audio

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    with (FIXTURE / "manifest.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="|"))[:5]
    transcriber = TinyAsrTranscriber()

    heard = [
        transcriber.language_of(decode_audio(str(FIXTURE / row["audio_file"])), "auto")
        for row in rows
    ]
    print(f"::notice title=tinylid::languages heard in 5 Persian clips: {heard}")

    assert heard == ["fa"] * len(rows)
    get_settings.cache_clear()
