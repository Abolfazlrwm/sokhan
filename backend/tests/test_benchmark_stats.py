"""Benchmark statistics: per-utterance aggregation and bootstrap intervals."""

import gzip
import hashlib
import json
import os
import sys

import pytest

BENCHMARKS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "benchmarks"))
if BENCHMARKS_DIR not in sys.path:
    sys.path.insert(0, BENCHMARKS_DIR)

import pack_lab  # noqa: E402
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


def test_cli_reproduces_the_browser_figures(capsys):
    """benchmarks/README.md quotes these from the browser session of 2027-01-01."""
    results = os.path.join(BENCHMARKS_DIR, "results")
    session = os.path.join(results, "browser-37-2027-01-01.json")
    overlap = os.path.join(results, "overlap", "aliyzd95-common_voice_26_0_fa.json")

    assert stats.main([session]) == 0
    assert "WER  12.8%  95% CI [7.4, 18.9]  (37 clips)" in capsys.readouterr().out

    held_out = ["--overlap", overlap, "--trained-on", "train", "validation"]
    persian, tinyasr = "armantee/whisper-base-persian-onnx", "tinyasr-fa"
    compare = ["--compare", session, "--model-a", persian, "--model-b", tinyasr]
    assert stats.main([session, *held_out, *compare]) == 0
    printed = capsys.readouterr().out
    assert "held-out subset: 14 of 37 clips" in printed
    assert "WER  22.8%  95% CI [12.0, 34.8]  (14 clips)" in printed
    assert "-5.0 points, 95% CI [-13.0, +2.1] -> inconclusive" in printed


def test_pack_comparison_keeps_empty_hypotheses_and_rejects_broken_pairs():
    refs = {"a": "سلام", "b": "روز بخیر"}
    clips = [
        {"audio": audio, "raw_hypothesis": "", **pack_lab.scoring.score_clip(text, "")}
        for audio, text in refs.items()
    ]
    run = {"model": "test", "clips": 2, "per_clip": clips[::-1]}
    assert pack_lab.checked_clips(run, refs) == clips
    for invalid in (clips[:1], clips * 2, [clips[0], clips[0]]):
        with pytest.raises(ValueError, match="missing, duplicate or extra"):
            pack_lab.checked_clips({**run, "per_clip": invalid}, refs)
    clips[0]["errors"] = 0
    with pytest.raises(ValueError, match="inconsistent score"):
        pack_lab.checked_clips(run, refs)


def test_pack_delta_uses_matched_clips_and_exact_corpus_rates():
    left = [_clip("a", 0, 1), _clip("b", 1, 5)]
    right = [_clip("b", 3, 5), _clip("a", 1, 1)]
    rates = pack_lab.compare(left, right, "errors", "ref_words")
    assert rates["fa"]["rate"] == "1/6"
    assert rates["en-fa"]["rate"] == "2/3"
    assert rates["en-fa_minus_fa"] == {"delta": "1/2", "ci95": ["2/5", "1"]}


def test_pack_lab_refuses_different_audio_or_decoder():
    session = json.loads(pack_lab.SESSION.read_text(encoding="utf-8"))
    run = pack_lab.select(session, "en-fa")
    run["tinyasr"]["library_commit"] = "other"
    with pytest.raises(ValueError, match="incompatible decoder"):
        pack_lab.accuracy(session)
    run["provenance"]["fixture_sha256"] = "different"
    with pytest.raises(ValueError, match="fixture changed"):
        pack_lab.accuracy(session)


def test_review_flags_disagreement_not_references():
    assert pack_lab.review_key("كی، ۲۳؟") == pack_lab.review_key("کي 23")
    assert pack_lab.review_key("می‌روم") == pack_lab.review_key("می روم")
    session = json.loads(pack_lab.SESSION.read_text(encoding="utf-8"))
    first, second = [pack_lab.select(session, pack)["per_clip"] for pack in pack_lab.PACKS]
    result = pack_lab.review(first, second)
    assert result["flagged_wrong"] + result["missed_wrong"] == sum(c["errors"] > 0 for c in first)
    assert result["flagged_correct"] + result["unflagged_correct"] == sum(
        c["errors"] == 0 for c in first
    )
    with pytest.raises(ValueError, match="unaligned"):
        pack_lab.review(first, second[::-1])


def test_repack_requires_the_pinned_input_and_compares_lossless_sizes():
    raw = bytes(range(256)) * 32
    packed = gzip.compress(raw)
    with pytest.raises(ValueError, match="unexpected Persian pack"):
        pack_lab.repack(packed, "wrong")
    report = pack_lab.repack(packed, hashlib.sha256(packed).hexdigest())
    assert report["bytes"]["uncompressed"] == len(raw)
    assert report["bytes"]["original_gzip"] == len(packed)
    assert report["bytes"]["gzip_9"] > 0 and report["bytes"]["xz_6"] > 0
