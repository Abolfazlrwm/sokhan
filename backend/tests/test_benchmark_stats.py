"""Benchmark statistics: per-utterance aggregation and bootstrap intervals (ASR-02/04)."""

import json
import os
import sys

import pytest

BENCHMARKS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "benchmarks"))
if BENCHMARKS_DIR not in sys.path:
    sys.path.insert(0, BENCHMARKS_DIR)

import stats  # noqa: E402


def _clip(audio, errors, words, reference="x"):
    return {"audio": audio, "errors": errors, "ref_words": words, "reference": reference}


def test_corpus_wer_sums_edits_over_reference_words():
    clips = [_clip("a", 1, 4), _clip("b", 3, 6)]
    assert stats.corpus_wer(clips) == pytest.approx(0.4)


def test_errors_are_recovered_from_old_records():
    """Pre-1.7 files have no `errors`: wer * ref_words gives it back exactly."""
    old = {"audio": "a", "wer": 0.3333, "ref_words": 9}
    assert stats.clip_counts(old) == (3, 9)
    old_chars = {"audio": "a", "cer": 0.25, "reference": "abcdefgh"}
    assert stats.clip_char_counts(old_chars) == (2, 8)


def test_bootstrap_interval_is_deterministic_and_brackets_the_estimate():
    clips = [_clip(str(i), i % 4, 5) for i in range(12)]
    low, high = stats.bootstrap_ci(clips)
    assert (low, high) == stats.bootstrap_ci(clips)
    assert low <= stats.corpus_wer(clips) <= high
    assert high > low


def test_identical_clips_have_a_degenerate_interval():
    clips = [_clip(str(i), 1, 4) for i in range(10)]
    assert stats.bootstrap_ci(clips) == (0.25, 0.25)


def test_paired_delta_detects_a_real_gap_and_flags_noise():
    better = [_clip(str(i), 0, 10) for i in range(20)]
    worse = [_clip(str(i), 5, 10) for i in range(20)]
    delta, low, high = stats.paired_delta_ci(worse, better)
    assert delta == pytest.approx(-0.5)
    assert high < 0  # clearly better

    noisy_a = [_clip(str(i), i % 3, 10) for i in range(12)]
    noisy_b = [_clip(str(i), (i + 1) % 3, 10) for i in range(12)]
    _, low, high = stats.paired_delta_ci(noisy_a, noisy_b)
    assert low <= 0 <= high  # the fixture cannot tell them apart


def test_paired_delta_requires_shared_clips():
    with pytest.raises(ValueError):
        stats.paired_delta_ci([_clip("a", 1, 2)], [_clip("b", 1, 2)])


def test_committed_baseline_matches_the_archived_per_clip_records():
    """baseline.json was recomputed from results.json; keep them consistent."""
    results_dir = os.path.join(BENCHMARKS_DIR, "results")
    with open(os.path.join(results_dir, "results.json"), encoding="utf-8") as handle:
        runs = {run["model"]: run for run in json.load(handle)["runs"]}
    with open(os.path.join(results_dir, "baseline.json"), encoding="utf-8") as handle:
        baseline = json.load(handle)["models"]
    for model, entry in baseline.items():
        summary = stats.summarize_run(runs[model])
        assert summary["wer"] == entry["wer"]
        assert summary["wer_ci95"] == entry["wer_ci95"]
        assert summary["cer"] == entry["cer"]


def test_cli_prints_intervals(capsys):
    path = os.path.join(BENCHMARKS_DIR, "results", "results.json")
    assert stats.main([path]) == 0
    assert "95% CI" in capsys.readouterr().out
