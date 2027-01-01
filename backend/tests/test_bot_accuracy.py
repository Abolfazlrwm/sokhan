"""The bot benchmark must compare the same recordings and count silence as deletions."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))

import bot_accuracy  # noqa: E402
import bot_voice  # noqa: E402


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


def test_published_bot_results_and_every_held_out_disagreement():
    root = bot_accuracy.ROOT
    path = root / "benchmarks/results/bot-37-2027-01-01.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    replay = bot_accuracy.session(saved["cpu"], saved["gpu"])
    assert {**replay, "run_id": saved["run_id"]} == saved
    page = (root / "bot/space/index.html").read_text(encoding="utf-8")
    differences = []
    for cpu, gpu in zip(replay["cpu"]["per_clip"], replay["gpu"]["per_clip"], strict=True):
        if cpu["audio"] not in replay["held_out_audio"] or cpu["hypothesis"] == gpu["hypothesis"]:
            continue
        differences.append(cpu["audio"])
        assert cpu["audio"] in page
        assert cpu["raw_hypothesis"] in page and gpu["raw_hypothesis"] in page
    assert len(differences) == page.count("<article>") == 3


def test_voice_conditions_reject_missing_or_repeated_inputs_and_count_silence():
    rows = [("clips/a.wav", "سلام")]
    files = {"a.wav": "input"}
    items = [
        {
            "variant": variant,
            "audio": "clips/a.wav",
            "sha256": "input",
            "pcm_sha256": variant,
            "raw_hypothesis": "",
            "lines": [],
        }
        for variant in ("wav", "opus", "hiss", "band")
    ]
    run = {"voice": {"review_below": 0.9}, "per_clip": items}
    grouped = bot_voice.grouped(run, rows, files)
    assert grouped["opus"][0]["errors"] == 1
    assert bot_voice.review_counts(grouped["opus"])["empty_transcripts"] == 1
    for broken in (items[:-1], items + [items[0]]):
        with pytest.raises(ValueError, match="missing or duplicate"):
            bot_voice.grouped({**run, "per_clip": broken}, rows, files)
    items[1]["pcm_sha256"] = items[0]["pcm_sha256"]
    with pytest.raises(ValueError, match="identical samples"):
        bot_voice.grouped(run, rows, files)


def test_cpu_recording_needs_no_gpu_or_token(monkeypatch, tmp_path):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_SHA", "testing")
    monkeypatch.setenv("GITHUB_RUN_ID", "testing")
    output = tmp_path / "voice.json"
    monkeypatch.setattr(sys, "argv", ["bot_voice", "cpu", str(output)])
    monkeypatch.setattr(bot_accuracy, "cpu_run", lambda fingerprint, voice: {"voice": voice})
    monkeypatch.setattr(bot_voice, "score", lambda run: {"comparisons": {}})
    bot_voice.main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["space"] is None and report["run"]["voice"] is True
