"""Benchmark scoring rules (normalization v3), re-scoring and training-overlap checks."""

import json
import os
import sys
from pathlib import Path

import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import overlap  # noqa: E402
import rescore  # noqa: E402
import scoring  # noqa: E402
import stats  # noqa: E402

RESULTS_DIR = BENCHMARKS_DIR / "results"


def _sessions() -> list[Path]:
    """Every stored benchmark_wer.py session (browser runs are scored in JavaScript)."""
    sessions = []
    for path in sorted(RESULTS_DIR.rglob("*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        runs = document.get("runs")
        if isinstance(runs, list) and runs and "per_clip" in runs[0] and "compute_type" in runs[0]:
            sessions.append(path)
    return sessions


def test_punctuation_no_longer_counts_as_a_word_error():
    reference, hypothesis = "بابام گفت بپوش ببین اندازت هست", "بابام گفت، بپوش ببین اندازت هست؟"
    assert scoring.edit_counts(
        scoring.normalize_for_wer(reference), scoring.normalize_for_wer(hypothesis)
    ) == (0, 0)
    # Under v2 the two punctuated tokens were substitutions.
    v2_words, _ = scoring.edit_counts(
        scoring.normalize_with_punctuation(reference),
        scoring.normalize_with_punctuation(hypothesis),
    )
    assert v2_words == 2


def test_every_unicode_punctuation_mark_becomes_a_word_boundary():
    assert scoring.normalize_for_wer("«سلام»؛ خوبی؟ آره… مرسی!") == "سلام خوبی اره مرسی"
    assert scoring.normalize_for_wer("سلام،دنیا") == "سلام دنیا"
    # Digits and letters are kept; only the marks go.
    assert scoring.normalize_for_wer("ساعت ۱۰ و 20 دقیقه.") == "ساعت ۱۰ و ۲۰ دقیقه"


def test_orthographic_variants_still_fold_before_scoring():
    # Arabic yeh/kaf, ZWNJ and a split prefix are spelling, not recognition.
    assert scoring.normalize_for_wer("مي كنم") == scoring.normalize_for_wer("می‌کنم")


def test_score_clip_records_both_normalizations():
    record = scoring.score_clip("سلام، حالت چطوره؟", "سلام حالت چطوره")
    assert record["errors"] == 0
    assert record["ref_words"] == 3
    assert record["errors_with_punctuation"] == 2
    assert record["ref_words_with_punctuation"] == 3
    assert record["wer"] == 0.0 and record["cer"] == 0.0
    assert record["hypothesis"] == "سلام حالت چطوره"


def test_empty_hypothesis_deletes_the_whole_reference():
    record = scoring.score_clip("یک دو سه", "")
    assert record["errors"] == 3
    assert record["char_errors"] == len("یک دو سه")
    assert record["hyp_words"] == 0


@pytest.mark.parametrize(
    ("reference", "hypothesis", "expected"),
    [
        ([], [], 0),
        (["a"], [], 1),
        ([], ["a", "b"], 2),
        (["a", "b", "c"], ["a", "b", "c"], 0),
        (["a", "b", "c"], ["a", "x", "c"], 1),
        (["a", "b", "c"], ["a", "c"], 1),
        (["a", "b"], ["x", "a", "b", "y"], 2),
        (list("kitten"), list("sitting"), 3),
    ],
)
def test_edit_distance(reference, hypothesis, expected):
    assert scoring.edit_distance(reference, hypothesis) == expected


@pytest.mark.parametrize("path", _sessions(), ids=lambda path: path.name)
def test_edit_counts_reproduce_every_stored_session(path):
    """The stored counts came from jiwer (or this module); both must agree exactly."""
    document = json.loads(path.read_text(encoding="utf-8"))
    checked = 0
    for run in document["runs"]:
        for clip in run["per_clip"]:
            if "errors" not in clip or "char_errors" not in clip:
                continue
            counts = scoring.edit_counts(clip["reference"], clip["hypothesis"])
            assert counts == (clip["errors"], clip["char_errors"]), clip["audio"]
            checked += 1
    if not checked:
        pytest.skip("session predates per-clip edit counts")


@pytest.mark.parametrize("path", _sessions(), ids=lambda path: path.name)
def test_v3_normalizer_is_idempotent_over_stored_output(path):
    """What makes re-scoring a session from its stored strings exact.

    A v3 session is re-scored from its raw transcripts, so one pass over them
    must give the stored text. Older sessions stored text normalized by an
    earlier version, which a v3 pass must turn into a fixed point. v3 is not
    idempotent everywhere: a suffix written after punctuation ("آیا، تر")
    stays a word of its own in one pass and joins in a second.
    """
    references = rescore.load_references()
    document = json.loads(path.read_text(encoding="utf-8"))
    current = document.get("normalization") == scoring.NORMALIZATION
    for run in document["runs"]:
        for clip in run["per_clip"]:
            if current:
                stored = clip["hypothesis"]
            else:
                stored = scoring.normalize_for_wer(clip["hypothesis"])
                assert scoring.normalize_for_wer(stored) == stored
            if "raw_hypothesis" in clip:
                assert scoring.normalize_for_wer(clip["raw_hypothesis"]) == stored
            if clip["audio"] in references:
                assert scoring.normalize_for_wer(references[clip["audio"]]) == (
                    scoring.normalize_for_wer(clip["reference"])
                )


def test_v3_normalization_keeps_clitics_written_apart():
    """The product joins "کرده ایم"; normalization v3 predates that and must not."""
    assert scoring.normalize_for_wer("بنزین تمام کرده ایم.") == "بنزین تمام کرده ایم"
    assert scoring.normalize_for_wer("یه کار حرفه ای") == "یه کار حرفه ای"
    # ZWNJ placement never moves a word boundary under v3.
    assert scoring.normalize_for_wer("جادههای") == scoring.normalize_for_wer("جاده‌های") == "جادههای"


def test_rescoring_separates_punctuation_from_word_errors():
    archived = RESULTS_DIR / "archive" / "20261208-094341-small-medium-large-v3-turbo.json"
    document = json.loads(archived.read_text(encoding="utf-8"))
    rescored = rescore.rescore_document(document, rescore.load_references())
    assert rescored["normalization"] == scoring.NORMALIZATION
    assert rescored["rescored"]["previous_normalization"].startswith("v2")
    turbo = next(run for run in rescored["runs"] if run["model"] == "large-v3-turbo")
    # 96 word edits with punctuation scored, 83 without (13 were punctuation).
    assert sum(clip["errors_with_punctuation"] for clip in turbo["per_clip"]) == 96
    assert sum(clip["errors"] for clip in turbo["per_clip"]) == 83
    assert turbo["wer"] == pytest.approx(83 / 263, abs=1e-4)
    assert turbo["wer_with_punctuation"] == pytest.approx(0.365, abs=1e-4)


def test_results_json_is_made_of_archived_sessions():
    """results.json: the 2026-12-08 transcripts re-scored, plus both engines at their pins."""
    archived = RESULTS_DIR / "archive" / "20261208-094341-small-medium-large-v3-turbo.json"
    rescored = rescore.rescore_document(
        json.loads(archived.read_text(encoding="utf-8")), rescore.load_references()
    )
    current = json.loads((RESULTS_DIR / "results.json").read_text(encoding="utf-8"))
    assert current["normalization"] == scoring.NORMALIZATION
    assert current["runs"][:3] == rescored["runs"]
    for run in current["runs"][3:]:
        session_file = current["sessions"][run["model"]].removeprefix("archive/")
        session = json.loads((RESULTS_DIR / "archive" / session_file).read_text(encoding="utf-8"))
        assert run in session["runs"]


def test_both_engines_are_benchmarked_at_their_pinned_commits():
    from sokhan.config import Settings
    from sokhan.core.tinyasr import PINNED_REVISION
    from sokhan.core.transcribe import DEFAULT_ENGINE, PINNED_MODEL_REVISIONS

    pack = Settings.model_fields["tinyasr_pack"].default
    baseline = json.loads((RESULTS_DIR / "baseline.json").read_text(encoding="utf-8"))
    workflow = (BENCHMARKS_DIR.parent / ".github" / "workflows" / "benchmark.yml").read_text(
        encoding="utf-8"
    )
    for spec in (
        f"tinyasr:{pack}@{PINNED_REVISION}",
        f"{DEFAULT_ENGINE}@{PINNED_MODEL_REVISIONS[DEFAULT_ENGINE]}",
    ):
        assert spec in baseline["models"]
        assert spec in workflow


def test_rescoring_is_a_fixed_point():
    archived = RESULTS_DIR / "archive" / "20261208-094341-small-medium-large-v3-turbo.json"
    references = rescore.load_references()
    once = rescore.rescore_document(json.loads(archived.read_text(encoding="utf-8")), references)
    twice = rescore.rescore_document(once, references)
    assert [run["per_clip"] for run in twice["runs"]] == [run["per_clip"] for run in once["runs"]]


def test_rescoring_refuses_clips_missing_from_the_manifest():
    run = {"model": "x", "per_clip": [{"audio": "clips/unknown.wav", "hypothesis": "سلام"}]}
    with pytest.raises(KeyError):
        rescore.rescore_run(run, {"clips/other.wav": "سلام"})


def test_rescore_cli_writes_a_session(tmp_path, capsys):
    archived = RESULTS_DIR / "archive" / "20261208-094341-small-medium-large-v3-turbo.json"
    out = tmp_path / "rescored.json"
    assert rescore.main([str(archived), "--write", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "| large-v3-turbo | 37 | 36.5% | 31.6%" in printed
    assert json.loads(out.read_text(encoding="utf-8"))["normalization"] == scoring.NORMALIZATION
    assert b"\r\n" not in out.read_bytes()


def test_find_overlap_matches_spelling_variants_and_counts_rows():
    fixture = [("a.wav", "سلام، دنیا!"), ("b.wav", "کتاب خوب"), ("c.wav", "جمله تازه")]
    report = overlap.find_overlap(
        fixture,
        {
            "train": ["سلام دنیا", "چیز دیگر", "سلام دنیا؟"],
            "validation": ["كتاب خوب"],  # Arabic kaf, same sentence
            "test": ["جمله تازه", "کتاب خوب"],
        },
    )
    assert report["splits"] == {
        "train": {"rows": 3},
        "validation": {"rows": 1},
        "test": {"rows": 2},
    }
    by_audio = {item["audio"]: item for item in report["fixture"]}
    assert by_audio["a.wav"]["found_in"] == ["train"]
    assert by_audio["a.wav"]["matches"] == {"train": 2}
    assert by_audio["b.wav"]["found_in"] == ["test", "validation"]
    assert by_audio["c.wav"]["found_in"] == ["test"]
    assert report["summary"] == {"test": 1, "test+validation": 1, "train": 1}


def test_clips_found_nowhere_are_summarized_as_none():
    report = overlap.find_overlap([("a.wav", "متن")], {"train": []})
    assert report["fixture"][0]["found_in"] == []
    assert report["summary"] == {"none": 1}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("data/train-00000-of-00002.parquet", "train"),
        ("data/validation-00000-of-00001.parquet", "validation"),
        ("default/test/0000.parquet", "test"),
        ("data/train-00000-of-00002.arrow", None),
        ("README.md", None),
        ("data/other-00000.parquet", None),
    ],
)
def test_split_of_recognizes_hub_shard_layouts(path, expected):
    assert overlap.split_of(path, ["train", "validation", "test"]) == expected


def test_committed_overlap_reports_cover_the_whole_fixture():
    references = rescore.load_references()
    reports = sorted((RESULTS_DIR / "overlap").glob("*.json"))
    assert reports, "no committed overlap report"
    for path in reports:
        report = json.loads(path.read_text(encoding="utf-8"))
        assert {item["audio"] for item in report["fixture"]} == set(references), path.name
        assert sum(report["summary"].values()) == len(references)
        assert len(report["revision"]) == 40  # pinned to a commit, not a branch


def _report(*items):
    return {
        "dataset": "example/cv",
        "splits": {"train": {"rows": 9}, "validation": {"rows": 3}, "test": {"rows": 3}},
        "fixture": [{"audio": audio, "found_in": found} for audio, found in items],
    }


def test_held_out_audio_excludes_the_splits_a_model_trained_on():
    report = _report(("a", ["train"]), ("b", ["test"]), ("c", ["validation"]), ("d", []))
    assert stats.held_out_audio(report, ["train"]) == {"b", "c", "d"}
    assert stats.held_out_audio(report, ["train", "validation"]) == {"b", "d"}


def test_held_out_audio_refuses_a_split_the_report_never_scanned():
    with pytest.raises(ValueError, match="dev"):
        stats.held_out_audio(_report(("a", [])), ["dev"])


def test_stats_cli_scores_only_the_held_out_clips(tmp_path, capsys):
    def clip(audio, errors):
        return {"audio": audio, "errors": errors, "ref_words": 10, "reference": "x"}

    session = {"runs": [{"model": "m", "per_clip": [clip("a", 10), clip("b", 1), clip("c", 2)]}]}
    results = tmp_path / "results.json"
    results.write_text(json.dumps(session), encoding="utf-8")
    report = tmp_path / "overlap.json"
    report.write_text(
        json.dumps(_report(("a", ["train"]), ("b", ["test"]), ("c", []))), encoding="utf-8"
    )
    assert stats.main([str(results), "--overlap", str(report), "--trained-on", "train"]) == 0
    printed = capsys.readouterr().out
    assert "held-out subset: 2 of 3 clips" in printed
    assert "WER  15.0%" in printed  # (1 + 2) / 20, the trained-on clip excluded


def test_stats_cli_requires_both_overlap_options(tmp_path):
    with pytest.raises(SystemExit):
        stats.main([os.fspath(RESULTS_DIR / "results.json"), "--trained-on", "train"])


def _benchmark_module():
    pytest.importorskip("faster_whisper")
    import benchmark_wer

    return benchmark_wer


def test_model_specs_pin_an_optional_revision():
    benchmark_wer = _benchmark_module()
    assert benchmark_wer.parse_model_spec("small") == ("small", None)
    assert benchmark_wer.parse_model_spec("org/model@abc123") == ("org/model", "abc123")
    for invalid in ("org/model@", "@abc"):
        with pytest.raises(ValueError):
            benchmark_wer.parse_model_spec(invalid)


def test_archive_labels_are_file_name_safe_and_short():
    benchmark_wer = _benchmark_module()
    assert benchmark_wer.archive_label("large-v3-turbo") == "large-v3-turbo"
    label = benchmark_wer.archive_label("org/model@" + "a" * 40)
    assert label == "org_model@" + "a" * 12
    assert "/" not in label


def test_the_loaded_snapshot_commit_is_recorded(tmp_path):
    benchmark_wer = _benchmark_module()
    snapshot = tmp_path / "models--org--model" / "snapshots" / ("b" * 40)
    snapshot.mkdir(parents=True)
    assert benchmark_wer.resolved_revision(str(snapshot)) == "b" * 40
    assert benchmark_wer.resolved_revision(str(tmp_path)) is None
