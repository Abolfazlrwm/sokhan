"""The bot benchmark must compare the same recordings and count silence as deletions."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))

import bot_accuracy  # noqa: E402


def test_fixture_matches_the_overlap_scan():
    rows, files, keep = bot_accuracy.fixture()
    assert len(keep) == 14
    assert len(rows) == len(files) == 37


def test_missing_or_duplicate_transcripts_cannot_change_the_denominator():
    rows = [("clips/a", "سلام"), ("clips/b", "خداحافظ")]
    item = {"audio": "clips/a", "sha256": "a", "raw_hypothesis": ""}
    for clips in ([item], [item, item]):
        with pytest.raises(ValueError, match="duplicate"):
            bot_accuracy.score_run({"per_clip": clips}, rows, {"a": "a", "b": "b"})
    with pytest.raises(ValueError, match="wrong recording"):
        bot_accuracy.score_run({"per_clip": [item]}, rows[:1], {"a": "other"})


def test_character_intervals_use_character_counts_and_keep_blank_outputs():
    def scored(raw):
        run = {"per_clip": [{"audio": "clips/a", "sha256": "a", "raw_hypothesis": raw}]}
        return bot_accuracy.score_run(run, [("clips/a", "سلام")], {"a": "a"})["per_clip"]

    result = bot_accuracy.comparison(scored("سلوز"), scored(""))
    assert result["cer"]["gpu"]["errors"] == 4
    assert result["wer"]["gpu_minus_cpu"]["ci95"] == [0, 0]
    assert result["cer"]["gpu_minus_cpu"]["ci95"] == [0.5, 0.5]
